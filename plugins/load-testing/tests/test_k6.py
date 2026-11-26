"""
End-to-end tests: scripts/run.sh drives real k6 against tests/fake_app.py.
Needs k6 on PATH (brew install k6). Run:
    python3 -I -m unittest discover -s plugins/load-testing/tests -p test_k6.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, '..', 'scripts', 'run.sh')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


PORT = free_port()
BASE = 'http://127.0.0.1:{}'.format(PORT)
SERVER = None

DOTENV = 'LOADTEST_FAKE_ADMIN_PASSWORD=secret\nLOADTEST_FAKE_WRONG_PASSWORD=nope\n'

CUSTOM_LOGIN = '''
export function login(http, ctx) {
    console.log('CUSTOM LOGIN USED');
    const page = http.get(ctx.base + ctx.loginPath, { jar: ctx.jar, headers: ctx.headers, tags: ctx.tags });
    const token = ctx.lw.csrfToken(page.body);
    const res = http.post(ctx.base + ctx.loginPath,
        { email: ctx.email, password: ctx.password, _token: token },
        { jar: ctx.jar, headers: ctx.headers, redirects: 0, tags: ctx.tags });
    const ok = res.status === 302 && String(res.headers.Location).indexOf('/dashboard') !== -1;
    return { ok: ok, reason: ok ? 'custom ok' : 'custom login rejected' };
}
'''


def account(email, pw_key='LOADTEST_FAKE_ADMIN_PASSWORD', login=None):
    a = {'email': email, 'password_env': pw_key}
    if login:
        a['login'] = login
    return a


FILAMENT = {'type': 'filament', 'path': '/admin/login'}


def env_file(**over):
    cfg = {
        'name': 'fake',
        'base_url': BASE,
        'login': {'type': 'form', 'path': '/login', 'success_path': '/dashboard'},
        'rate_limits': {'probe_pace_seconds': 0.05, 'login_gap_seconds': 0,
                        'initial_wait_seconds': 0, 'allowlisted': True},
        'floor': {'static_asset': 'auto', 'not_found_path': '/zz-latency-probe-404'},
        'accounts': {
            'admin': account('admin@x'),
            'wrong': account('admin@x', 'LOADTEST_FAKE_WRONG_PASSWORD'),
            'twofa': account('2fa@x'),
            'fil': account('admin@x', login=FILAMENT),
            'filwrong': account('admin@x', 'LOADTEST_FAKE_WRONG_PASSWORD', FILAMENT),
            'fil2fa': account('2fa@x', login=FILAMENT),
            'custom': account('admin@x', login={'type': 'custom', 'path': '/login'}),
            'nokey': account('admin@x', 'LOADTEST_FAKE_ABSENT_PASSWORD'),
        },
        'pages': [
            {'path': '/dashboard', 'account': 'admin'},
            {'path': '/orders/1', 'account': 'admin'},
            {'path': '/orders/2', 'account': 'admin'},
            {'path': '/public', 'account': None},
        ],
    }
    cfg.update(over)
    return cfg


def make_project(cfg, login_js=None):
    root = os.path.realpath(tempfile.mkdtemp())
    subprocess.run(['git', 'init', '-q', root], check=True)
    os.makedirs(os.path.join(root, 'loadtest', 'environments'))
    with open(os.path.join(root, 'loadtest', 'environments', 'fake.json'), 'w') as f:
        json.dump(cfg, f)
    with open(os.path.join(root, '.env'), 'w') as f:
        f.write(DOTENV)
    if login_js:
        with open(os.path.join(root, 'loadtest', 'login.js'), 'w') as f:
            f.write(login_js)
    return root


def run(project, *args, timeout=180):
    res = subprocess.run([RUN, *args], cwd=project, capture_output=True, text=True, timeout=timeout)
    return res.returncode, res.stdout + res.stderr


def setUpModule():
    global SERVER
    if not shutil.which('k6'):
        raise unittest.SkipTest('k6 not installed')
    SERVER = subprocess.Popen([sys.executable, '-I', os.path.join(HERE, 'fake_app.py'), str(PORT)],
                              stdout=subprocess.PIPE)
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + '/public', timeout=1)
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError('fake app did not start')


def tearDownModule():
    if SERVER:
        SERVER.terminate()
        SERVER.wait()


class CheckLogin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = make_project(env_file())

    def check(self, acct):
        return run(self.project, 'check-login', 'fake', '--account', acct)

    def test_form_login_ok(self):
        rc, out = self.check('admin')
        self.assertEqual(rc, 0, out)
        self.assertIn('LOGIN admin OK', out)

    def test_form_login_wrong_password_fails(self):
        rc, out = self.check('wrong')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('LOGIN wrong FAILED', out)
        self.assertIn('login', out.split('LOGIN wrong FAILED', 1)[1].splitlines()[0])

    def test_form_login_2fa_refused(self):
        rc, out = self.check('twofa')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('2fa', out.split('LOGIN twofa FAILED', 1)[1].splitlines()[0])

    def test_filament_login_ok(self):
        # Also proves the update URI comes from data-update-uri, not the "uri" decoy.
        rc, out = self.check('fil')
        self.assertEqual(rc, 0, out)
        self.assertIn('LOGIN fil OK', out)

    def test_filament_wrong_password_fails(self):
        rc, out = self.check('filwrong')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('no redirect', out.split('LOGIN filwrong FAILED', 1)[1].splitlines()[0])

    def test_filament_2fa_refused(self):
        rc, out = self.check('fil2fa')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('2fa', out.split('LOGIN fil2fa FAILED', 1)[1].splitlines()[0])

    def test_missing_password_key_named(self):
        rc, out = self.check('nokey')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('LOADTEST_FAKE_ABSENT_PASSWORD', out)
        self.assertNotIn('secret', out)

    def test_unknown_account_named(self):
        rc, out = self.check('ghost')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('ghost', out)


class CustomLogin(unittest.TestCase):
    def test_custom_login_used(self):
        project = make_project(env_file(), login_js=CUSTOM_LOGIN)
        rc, out = run(project, 'check-login', 'fake', '--account', 'custom')
        self.assertEqual(rc, 0, out)
        self.assertIn('CUSTOM LOGIN USED', out)
        self.assertIn('LOGIN custom OK', out)

    def test_custom_login_missing_file(self):
        project = make_project(env_file())
        rc, out = run(project, 'check-login', 'fake', '--account', 'custom')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('loadtest/login.js is missing', out)


class VerifyRoutes(unittest.TestCase):
    def project(self, pages):
        return make_project(env_file(accounts={'admin': account('admin@x')}, pages=pages))

    def test_verify_ok_pages(self):
        rc, out = run(self.project([{'path': '/dashboard', 'account': 'admin'},
                                    {'path': '/orders/1', 'account': 'admin'}]), 'verify', 'fake')
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r'VERIFY 200 \d+ms admin /dashboard')
        self.assertRegex(out, r'VERIFY 200 \d+ms admin /orders/1')
        self.assertIn('VERIFY SUMMARY ok=2 bad=0', out)

    def test_verify_reports_302_as_not_visible(self):
        rc, out = run(self.project([{'path': '/reports', 'account': None}]), 'verify', 'fake')
        self.assertNotEqual(rc, 0, out)
        self.assertRegex(out, r'VERIFY 302 \d+ms - /reports')
        self.assertIn('VERIFY SUMMARY ok=0 bad=1', out)

    def test_verify_unauthenticated_page(self):
        rc, out = run(self.project([{'path': '/public', 'account': None}]), 'verify', 'fake')
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r'VERIFY 200 \d+ms - /public')

    def test_verify_member_pages(self):
        cfg = env_file(accounts={'pool': {'password_env': 'LOADTEST_FAKE_ADMIN_PASSWORD', 'members': [
            {'email': 'admin@x', 'pages': ['/orders/1']},
            {'email': 'cust@x', 'pages': ['/orders/2']}]}},
            pages=[{'path': '/dashboard', 'account': 'pool'}])
        rc, out = run(make_project(cfg), 'verify', 'fake')
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r'VERIFY 200 \d+ms pool:admin@x /orders/1')
        self.assertRegex(out, r'VERIFY 200 \d+ms pool:cust@x /orders/2')
        self.assertIn('VERIFY SUMMARY ok=4 bad=0', out)


def run_dir(out):
    lines = [l for l in out.splitlines() if l.startswith('RUN_DIR=')]
    assert lines, out
    return lines[-1].split('=', 1)[1]


def read(path):
    with open(path) as f:
        return f.read()


class Probe(unittest.TestCase):
    def project(self, pages, **rate):
        limits = {'probe_pace_seconds': 0.05, 'login_gap_seconds': 0, 'initial_wait_seconds': 0,
                  'backoff_seconds': 0.1, 'allowlisted': False}
        limits.update(rate)
        return make_project(env_file(accounts={'admin': account('admin@x')}, pages=pages,
                                     rate_limits=limits))

    PAGES = [{'path': '/dashboard', 'account': 'admin'}, {'path': '/orders/1', 'account': 'admin'},
             {'path': '/public', 'account': None}]

    def test_probe_writes_run_folder(self):
        project = self.project(self.PAGES)
        rc, out = run(project, 'probe', 'fake', '--minutes', '0.1')
        self.assertEqual(rc, 0, out)
        self.assertIn('PROBE fake ' + BASE, out)
        self.assertIn('allowlisted=false', out)
        d = run_dir(out)
        for f in ('stats.json', 'requests.csv', 'pages.csv', 'pages.md', 'facts.json', 'console.log'):
            self.assertTrue(os.path.getsize(os.path.join(d, f)) > 0, f)
        pages = read(os.path.join(d, 'pages.csv'))
        for route in ('(floor) 404', '(floor) static', '/dashboard', '/orders/:id', '/public'):
            self.assertIn(route, pages)
        self.assertNotIn('/login', pages)
        facts = json.loads(read(os.path.join(d, 'facts.json')))
        self.assertFalse(facts['compromised'], facts)
        self.assertEqual(facts['bad_status'], 0, facts)

    def test_probe_compares_with_previous(self):
        project = self.project(self.PAGES)
        run(project, 'probe', 'fake', '--minutes', '0.05')
        rc, out = run(project, 'probe', 'fake', '--minutes', '0.05')
        self.assertEqual(rc, 0, out)
        compare = read(os.path.join(run_dir(out), 'compare.md'))
        self.assertIn('`/dashboard`', compare)

    def test_probe_skips_load_test_pool(self):
        pool = {'password_env': 'LOADTEST_FAKE_ADMIN_PASSWORD', 'members': [
            {'email': 'cust@x', 'pages': ['/orders/2']}]}
        cfg = env_file(accounts={'admin': account('admin@x'), 'pool': pool},
                       pages=[{'path': '/dashboard', 'account': 'admin'}],
                       load_test={'account': 'pool'},
                       rate_limits={'probe_pace_seconds': 0.05, 'login_gap_seconds': 0,
                                    'initial_wait_seconds': 0, 'backoff_seconds': 0.1})
        rc, out = run(make_project(cfg), 'probe', 'fake', '--minutes', '0.05')
        self.assertEqual(rc, 0, out)
        self.assertNotIn('cust@x', out)
        pages = read(os.path.join(run_dir(out), 'pages.csv'))
        self.assertIn('/dashboard', pages)
        self.assertNotIn('/orders/:id', pages)

    def test_probe_missing_key_fails_before_waiting(self):
        cfg = env_file(accounts={'admin': account('admin@x', 'LOADTEST_FAKE_ABSENT_PASSWORD')},
                       pages=[{'path': '/dashboard', 'account': 'admin'}],
                       rate_limits={'probe_pace_seconds': 0.05, 'login_gap_seconds': 0,
                                    'initial_wait_seconds': 30})
        start = time.time()
        rc, out = run(make_project(cfg), 'probe', 'fake', '--minutes', '0.05')
        self.assertLess(time.time() - start, 20, out)
        self.assertNotEqual(rc, 0, out)
        self.assertIn('LOADTEST_FAKE_ABSENT_PASSWORD', out)
        self.assertNotIn('RUN_DIR=', out)

    def test_probe_429_marks_compromised(self):
        project = self.project(self.PAGES + [{'path': '/limited', 'account': None}])
        rc, out = run(project, 'probe', 'fake', '--minutes', '0.05')
        facts = json.loads(read(os.path.join(run_dir(out), 'facts.json')))
        self.assertGreater(facts['rate_limited_429'], 0, out)
        self.assertTrue(facts['compromised'])


class Load(unittest.TestCase):
    def project(self):
        pool = {'password_env': 'LOADTEST_FAKE_ADMIN_PASSWORD', 'members': [
            {'email': 'admin@x', 'pages': ['/orders/1']},
            {'email': 'cust@x', 'pages': ['/orders/2']}]}
        return make_project(env_file(accounts={'pool': pool},
                                     pages=[{'path': '/dashboard', 'account': 'pool'}],
                                     load_test={'account': 'pool'}))

    def test_load_smoke_profile(self):
        rc, out = run(self.project(), 'load', 'fake', 'smoke')
        self.assertEqual(rc, 0, out)
        self.assertIn('LOAD fake ' + BASE + ' profile=smoke', out)
        d = run_dir(out)
        pages = read(os.path.join(d, 'pages.csv'))
        self.assertIn('/orders/:id', pages)
        self.assertIn('/dashboard', pages)
        self.assertIn('http_req_duration', read(os.path.join(d, 'pages.md')))
        facts = json.loads(read(os.path.join(d, 'facts.json')))
        self.assertFalse(facts['compromised'], facts)
        self.assertEqual(facts['bad_status'], 0, facts)

    def test_load_page_speed_profile(self):
        os.environ['SAMPLE_MINUTES'] = '0.05'
        os.environ['PAGE_SPEED_VUS'] = '2'
        try:
            rc, out = run(self.project(), 'load', 'fake', 'page_speed')
        finally:
            del os.environ['SAMPLE_MINUTES'], os.environ['PAGE_SPEED_VUS']
        self.assertEqual(rc, 0, out)
        pages = read(os.path.join(run_dir(out), 'pages.csv'))
        self.assertIn('/orders/:id', pages)
        self.assertIn('/dashboard', pages)

    def test_load_unknown_profile_lists_names(self):
        rc, out = run(self.project(), 'load', 'fake', 'nonsense')
        self.assertNotEqual(rc, 0, out)
        self.assertIn('nonsense', out)
        for name in ('aggressive', 'spike', 'limit_pushed', 'login_test', 'page_speed', 'smoke'):
            self.assertIn(name, out)


if __name__ == '__main__':
    unittest.main()
