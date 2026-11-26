import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ANALYSIS = os.path.join(HERE, '..', 'analysis')
FIXTURE = os.path.join(HERE, 'fixtures', 'requests.csv')


def run(script, *args):
    return subprocess.run([sys.executable, '-I', os.path.join(ANALYSIS, script), *args],
                          capture_output=True, text=True)


def analyze(*extra):
    out = os.path.join(tempfile.mkdtemp(), 'pages.csv')
    res = run('analyze_pages.py', FIXTURE, '--metric', 'http_req_waiting', '--out', out, *extra)
    assert res.returncode == 0, res.stdout + res.stderr
    with open(out) as f:
        return {r['route']: r for r in csv.DictReader(f)}, res.stdout


class AnalyzePages(unittest.TestCase):
    def test_ids_collapse(self):
        rows, _ = analyze()
        self.assertEqual(rows['/orders/:id']['n'], '2')
        self.assertAlmostEqual(float(rows['/orders/:id']['p50']), 200.0)

    def test_login_rows_excluded(self):
        rows, _ = analyze()
        self.assertNotIn('/admin/login', rows)

    def test_setup_rows_excluded(self):
        rows, _ = analyze()
        self.assertNotIn('/', rows)

    def test_floor_404_counted(self):
        rows, out = analyze()
        self.assertEqual(rows['(floor) 404']['n'], '1')
        self.assertAlmostEqual(float(rows['(floor) 404']['p50']), 400.0)
        self.assertEqual(rows['(floor) static']['n'], '1')
        self.assertIn('(floor) 404', out)

    def test_302_is_error_not_sample(self):
        rows, _ = analyze()
        self.assertEqual(rows['/reports']['n'], '0')
        self.assertEqual(rows['/reports']['errors'], '1')

    def test_all_failed_page_has_no_percentiles(self):
        rows, out = analyze()
        self.assertEqual(rows['/reports']['p50'], '')
        self.assertEqual(rows['/reports']['p95'], '')
        line = [l for l in out.splitlines() if '`/reports`' in l][0]
        self.assertNotIn('| 0 | 0 |', line.replace(' ', ' '))
        self.assertIn('n/a', line)

    def test_metric_selects_rows(self):
        out = os.path.join(tempfile.mkdtemp(), 'pages.csv')
        res = run('analyze_pages.py', FIXTURE, '--metric', 'http_req_duration', '--out', out)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(out) as f:
            rows = {r['route']: r for r in csv.DictReader(f)}
        self.assertAlmostEqual(float(rows['/orders/:id']['p50']), 999.0)


class ComparePages(unittest.TestCase):
    def _csv(self, rows):
        path = os.path.join(tempfile.mkdtemp(), 'p.csv')
        with open(path, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['route', 'n', 'errors', 'p50', 'p95', 'p99', 'avg', 'max'])
            w.writeheader()
            for r in rows:
                w.writerow(r)
        return path

    def test_compare_deltas(self):
        base = {'n': 5, 'errors': 0, 'p99': 1, 'avg': 1, 'max': 1}
        before = self._csv([dict(base, route='/a', p50=100, p95=200)])
        after = self._csv([dict(base, route='/a', p50=150, p95=200)])
        res = run('compare_pages.py', before, after)
        self.assertEqual(res.returncode, 0, res.stderr)
        line = [l for l in res.stdout.splitlines() if '`/a`' in l][0]
        self.assertIn('+50', line)
        self.assertIn('+50%', line)


    def test_compare_skips_pages_without_samples(self):
        base = {'errors': 0, 'p99': 1, 'avg': 1, 'max': 1}
        before = self._csv([dict(base, route='/dash', n=3, p50=110, p95=119)])
        after = self._csv([dict(base, route='/dash', n=0, errors=3, p50='', p95='')])
        res = run('compare_pages.py', before, after)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn('-100%', res.stdout)
        self.assertNotIn('| `/dash`', res.stdout)
        self.assertIn('No successful samples', res.stdout)
        self.assertIn('`/dash`', res.stdout)

    def test_compare_names_runs_not_paths(self):
        base = {'n': 5, 'errors': 0, 'p99': 1, 'avg': 1, 'max': 1}
        before = self._csv([dict(base, route='/a', p50=100, p95=200)])
        after = self._csv([dict(base, route='/a', p50=100, p95=200)])
        res = run('compare_pages.py', before, after)
        self.assertNotIn(os.path.dirname(before), res.stdout)
        self.assertIn(os.path.basename(os.path.dirname(before)), res.stdout)


class RunFacts(unittest.TestCase):
    def _facts(self, metrics):
        path = os.path.join(tempfile.mkdtemp(), 'stats.json')
        with open(path, 'w') as f:
            json.dump({'metrics': metrics}, f)
        res = run('run_facts.py', path)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_run_facts_compromised_on_429(self):
        facts = self._facts({'checks': {'passes': 9, 'fails': 1, 'value': 0.9},
                             'rate_limited_429': {'count': 2, 'rate': 0.1}})
        self.assertEqual(facts['rate_limited_429'], 2)
        self.assertEqual(facts['checks_failed'], 1)
        self.assertTrue(facts['compromised'])

    def test_run_facts_clean_when_counters_absent(self):
        facts = self._facts({'checks': {'passes': 9, 'fails': 0, 'value': 1}})
        self.assertEqual(facts['rate_limited_429'], 0)
        self.assertEqual(facts['login_failures'], 0)
        self.assertFalse(facts['compromised'])

    def test_run_facts_compromised_on_login_failure(self):
        facts = self._facts({'checks': {'passes': 9, 'fails': 0, 'value': 1},
                             'login_failures': {'passes': 1, 'fails': 3, 'value': 0.25}})
        self.assertEqual(facts['login_failures'], 1)
        self.assertTrue(facts['compromised'])


if __name__ == '__main__':
    unittest.main()
