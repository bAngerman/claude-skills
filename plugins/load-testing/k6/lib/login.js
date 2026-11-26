// Login strategies. Each returns { ok, reason }; ok is true only when the session is
// genuinely authenticated. All login requests are tagged phase=login so analysis
// leaves them out of page timings.
import http from 'k6/http';
import * as lw from './livewire.js';
import { accountLogin } from './config.js';
import { login as customLogin } from '../custom-login.js';

const VERBOSE = __ENV.LOADTEST_MODE === 'check-login';
function step(msg) { if (VERBOSE) console.log('  ' + msg); }

function pathOf(url) {
    return String(url || '').replace(/^https?:\/\/[^/]+/, '').split('?')[0].replace(/\/+$/, '') || '/';
}

function formLogin(cfg, block, identity, jar, tags) {
    const base = cfg.baseUrl;
    const params = { jar: jar, headers: cfg.headers, tags: tags, redirects: 0 };
    const page = http.get(base + block.path, params);
    step(`GET ${block.path} -> ${page.status}`);
    if (page.status !== 200) return { ok: false, reason: `login page ${block.path} returned ${page.status}` };
    const token = lw.csrfToken(page.body);
    if (!token) return { ok: false, reason: `no CSRF token on ${block.path}` };
    const res = http.post(base + block.path,
        { email: identity.email, password: identity.password, _token: token }, params);
    const location = res.headers.Location || '';
    step(`POST ${block.path} -> ${res.status} ${location}`);
    if (res.status === 429) return { ok: false, reason: 'login rate limited (429)' };
    if (res.status === 419) return { ok: false, reason: 'login rejected: CSRF/session expired (419)' };
    if (res.status !== 302 && res.status !== 303) {
        return { ok: false, reason: `login POST returned ${res.status}, expected a redirect` };
    }
    if (/two-factor/i.test(location)) return { ok: false, reason: '2fa: this account has two-factor authentication on' };
    if (pathOf(location) === pathOf(block.path)) {
        return { ok: false, reason: 'login rejected: redirected back to the login page (bad credentials or rate limited)' };
    }
    const success = block.success_path || '/';
    const check = http.get(base + success, params);
    step(`GET ${success} -> ${check.status}`);
    if (check.status !== 200) {
        return { ok: false, reason: `login session not established: GET ${success} returned ${check.status}` };
    }
    return { ok: true, reason: 'ok' };
}

function filamentLogin(cfg, block, identity, jar, tags) {
    const base = cfg.baseUrl;
    const component = block.component || 'Filament\\Auth\\Pages\\Login';
    const method = block.method || 'authenticate';
    const page = http.get(base + block.path, { jar: jar, headers: cfg.headers, tags: tags, redirects: 0 });
    step(`GET ${block.path} -> ${page.status}`);
    if (page.status !== 200) return { ok: false, reason: `login page ${block.path} returned ${page.status}` };
    const csrf = lw.csrfToken(page.body);
    const uri = lw.updateUri(page.body, base);
    const snap = lw.findSnapshot(page.body, component);
    step(`update uri ${uri}; component ${component} ${snap ? 'found' : 'NOT found'}`);
    if (!csrf) return { ok: false, reason: `no CSRF token on ${block.path}` };
    if (!snap) return { ok: false, reason: `login component ${component} not found on ${block.path}` };
    const res = http.post(uri, JSON.stringify({
        _token: csrf,
        components: [{
            snapshot: snap,
            updates: { 'data.email': identity.email, 'data.password': identity.password },
            calls: [{ path: '', method: method, params: [] }],
        }],
    }), { jar: jar, headers: lw.livewireHeaders(csrf, base, base + block.path, cfg.headers), tags: tags });
    step(`POST ${pathOf(uri)} (${method}) -> ${res.status}`);
    if (res.status === 429) return { ok: false, reason: 'login rate limited (429)' };
    if (res.status === 419) return { ok: false, reason: 'login rejected: CSRF/session expired (419)' };
    if (res.status !== 200) return { ok: false, reason: `login update returned ${res.status}` };
    if (lw.hasRedirect(res.body)) return { ok: true, reason: 'ok' };
    const mfa = lw.responseSnapshots(res.body).some(function (s) {
        return s.data && s.data.userUndertakingMultiFactorAuthentication;
    });
    if (mfa) return { ok: false, reason: '2fa: this account has two-factor authentication on' };
    return { ok: false, reason: 'no redirect: bad credentials or rate limited' };
}

export function login(cfg, accountName, identity, jar) {
    const block = accountLogin(cfg, accountName);
    const tags = { phase: 'login', acct: accountName };
    if (block.type === 'form') return formLogin(cfg, block, identity, jar, tags);
    if (block.type === 'filament') return filamentLogin(cfg, block, identity, jar, tags);
    if (block.type === 'custom') {
        const r = customLogin(http, {
            base: cfg.baseUrl, loginPath: block.path, login: block,
            email: identity.email, password: identity.password,
            jar: jar, headers: cfg.headers, tags: tags, lw: lw, verbose: VERBOSE,
        });
        if (!r || typeof r.ok !== 'boolean') return { ok: false, reason: 'custom login did not return { ok, reason }' };
        return r;
    }
    return { ok: false, reason: `unknown login type '${block.type}' (form, filament, custom)` };
}
