// Paced probe: low-volume p50/p95 per page, safe to run against production.
//
// One VU, one long iteration. Waits out the rate-limit window, logs each account in
// once (login_gap_seconds apart; the load_test.account pool is left out), then round-robins a shuffled plan of every page plus
// two floor probes - a static asset (network/CDN cost, no PHP) and a bare 404 (the fixed
// cost of booting the app) - at one request every probe_pace_seconds. Every run carries
// its own floors, so a slower run can be told apart from a slower network.
//
// A 429 means the probe was rate limited: it is counted (rate_limited_429), the probe
// backs off, and the run is reported as compromised rather than slow.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Rate } from 'k6/metrics';
import { loadConfig, accountIdentities, pagesFor, publicPages, pageTag, allowlisted } from './lib/config.js';
import { login } from './lib/login.js';

const MINUTES = parseFloat(__ENV.LOADTEST_MINUTES || '30');
const cfg = loadConfig();
const limits = cfg.rateLimits;
const PACE = Number(limits.probe_pace_seconds !== undefined ? limits.probe_pace_seconds : 10.5);
const LOGIN_GAP = Number(limits.login_gap_seconds !== undefined ? limits.login_gap_seconds : 50);
const INITIAL_WAIT = Number(limits.initial_wait_seconds !== undefined ? limits.initial_wait_seconds : 65);
const BACKOFF = Number(limits.backoff_seconds !== undefined ? limits.backoff_seconds : 30);
const NOT_FOUND = cfg.floor.not_found_path || '/zz-latency-probe-404';

// Resolve every probed account's credentials now, at init: a missing .env key must stop
// the run before the rate-limit wait, not surface 65 s later as a compromised probe.
Object.keys(cfg.accounts).filter(function (n) { return n !== cfg.loadTest.account; })
    .forEach(function (n) { accountIdentities(cfg, n); });

export const options = {
    scenarios: {
        probe: {
            executor: 'per-vu-iterations', vus: 1, iterations: 1,
            maxDuration: Math.ceil(MINUTES + 20) + 'm',
        },
    },
};

const rateLimited = new Counter('rate_limited_429');
const badStatus = new Counter('bad_status');
const loginFailures = new Rate('login_failures');

function shuffle(a) {
    for (let i = a.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        const x = a[i]; a[i] = a[j]; a[j] = x;
    }
    return a;
}

function staticFloor() {
    const configured = cfg.floor.static_asset;
    if (configured && configured !== 'auto') return configured;
    // The home page often redirects to login, so look on every login page too.
    const candidates = ['/'];
    [cfg.login].concat(Object.keys(cfg.accounts).map(function (n) { return cfg.accounts[n].login; }))
        .forEach(function (b) { if (b && b.path && candidates.indexOf(b.path) === -1) candidates.push(b.path); });
    for (let i = 0; i < candidates.length; i++) {
        const res = http.get(cfg.baseUrl + candidates[i], { headers: cfg.headers, tags: { phase: 'setup' } });
        const m = String(res.body || '').match(/(\/build\/assets\/[^"'\s]+\.css)/);
        if (m) return m[1];
    }
    console.warn('no /build/assets/*.css found for the static floor; using /favicon.ico (set floor.static_asset)');
    return '/favicon.ico';
}

export default function () {
    console.log(`PROBE ${cfg.name} ${cfg.baseUrl} minutes=${MINUTES} pace=${PACE}s allowlisted=${allowlisted(cfg)}`);
    sleep(INITIAL_WAIT);

    const plan = [];
    let firstLogin = true;
    // The load-test pool is for load tests: logging in every member would spend the
    // login rate limit before sampling starts. Probe the other accounts.
    const pool = cfg.loadTest.account;
    Object.keys(cfg.accounts).filter(function (n) { return n !== pool; }).forEach(function (name) {
        let identities;
        try {
            identities = accountIdentities(cfg, name);
        } catch (e) {
            console.error(`login ${name} skipped: ${e.message}`);
            loginFailures.add(true);
            return;
        }
        const own = identities.filter(function (i) { return i.pages.length > 0; });
        (own.length ? own : [identities[0]]).forEach(function (identity) {
            const pages = pagesFor(cfg, name, identity);
            if (!pages.length) return;
            if (!firstLogin) sleep(LOGIN_GAP);
            firstLogin = false;
            const jar = new http.CookieJar();
            const result = login(cfg, name, identity, jar);
            loginFailures.add(!result.ok);
            if (!result.ok) {
                console.error(`login ${name} (${identity.email}) failed: ${result.reason} - its pages are skipped`);
                return;
            }
            console.log(`login ${name} (${identity.email}) OK`);
            pages.forEach(function (path) { plan.push({ acct: name, jar: jar, path: path, kind: 'page' }); });
        });
    });
    publicPages(cfg).forEach(function (path) {
        plan.push({ acct: 'none', jar: null, path: path, kind: 'page' });
    });
    plan.push({ acct: 'none', jar: null, path: staticFloor(), kind: 'static' });
    plan.push({ acct: 'none', jar: null, path: NOT_FOUND, kind: 'notfound' });

    const endAt = Date.now() + MINUTES * 60 * 1000;
    let round = 0;
    while (Date.now() < endAt) {
        round++;
        const order = shuffle(plan.slice());
        for (let i = 0; i < order.length && Date.now() < endAt; i++) {
            const it = order[i];
            const res = http.get(cfg.baseUrl + it.path, {
                jar: it.jar || new http.CookieJar(), headers: cfg.headers, redirects: 0,
                tags: { page: pageTag(it.path), acct: it.acct, kind: it.kind, phase: 'sample', round: String(round) },
            });
            const want = it.kind === 'notfound' ? 404 : 200;
            check(res, { 'expected status': function (r) { return r.status === want; } });
            if (res.status === 429) {
                rateLimited.add(1);
                console.warn(`429 on ${it.path} (round ${round}) - backing off ${BACKOFF}s`);
                sleep(BACKOFF);
            } else if (res.status !== want) {
                badStatus.add(1);
                console.warn(`${res.status} on ${it.acct} ${it.path} (round ${round})`);
            }
            sleep(PACE);
        }
        console.log(`round ${round} done`);
    }
}
