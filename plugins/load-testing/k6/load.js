// Load test: the profile named in LOADTEST_PROFILE (see profiles.js) against the pool
// named by load_test.account in the environment file.
//
// Default exec (smoke, aggressive, spike, limit_pushed): each VU takes pool member
// (vu - 1) % members, logs in every iteration (k6 resets cookies between iterations),
// and GETs a random 2-5 of that member's pages with 1-3s pauses.
// A meaningful load test assumes the tester's IP is exempt from the environment's rate
// limits; any 429 is counted and marks the run compromised.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Rate } from 'k6/metrics';
import { vu } from 'k6/execution';
import { loadConfig, accountIdentities, pagesFor, pageTag, allowlisted } from './lib/config.js';
import { login } from './lib/login.js';
import { profiles } from './profiles.js';

const PROFILE = __ENV.LOADTEST_PROFILE || '';
if (!profiles[PROFILE]) {
    throw new Error(`unknown profile '${PROFILE}' - use one of: ${Object.keys(profiles).join(', ')}`);
}
export const options = profiles[PROFILE];

const cfg = loadConfig();
const POOL = cfg.loadTest.account;
if (!POOL) throw new Error('load_test.account is not set in the environment file');
const members = accountIdentities(cfg, POOL);
const SAMPLE_WINDOW_MS = (parseFloat(__ENV.SAMPLE_MINUTES) || 5.5) * 60 * 1000;

const loginFailures = new Rate('login_failures');
const loginErrors = new Counter('login_errors');
const rateLimited = new Counter('rate_limited_429');
const badStatus = new Counter('bad_status');

function member() {
    return members[(vu.idInTest - 1) % members.length];
}

function visit(path) {
    return {
        url: cfg.baseUrl + path,
        tags: { page: pageTag(path), acct: POOL, kind: 'page', phase: 'sample' },
    };
}

function get(path, jar) {
    const v = visit(path);
    const res = http.get(v.url, { jar: jar, headers: cfg.headers, redirects: 0, tags: v.tags });
    check(res, { 'page loaded': function (r) { return r.status === 200; } });
    if (res.status === 429) rateLimited.add(1);
    else if (res.status !== 200) badStatus.add(1);
    return res;
}

function signIn(identity, jar) {
    const result = login(cfg, POOL, identity, jar);
    loginFailures.add(!result.ok);
    if (!result.ok) console.error(`login ${identity.email} failed: ${result.reason}`);
    return result.ok;
}

export function setup() {
    const peak = options.stages
        ? Math.max.apply(null, options.stages.map(function (s) { return s.target; }))
        : (options.vus || 1);
    console.log(`LOAD ${cfg.name} ${cfg.baseUrl} profile=${PROFILE} peak_vus=${peak} ` +
        `pool=${POOL} (${members.length} accounts) allowlisted=${allowlisted(cfg)}`);
}

export default function () {
    const identity = member();
    const jar = new http.CookieJar();
    if (!signIn(identity, jar)) { loginErrors.add(1); return; }
    const pages = pagesFor(cfg, POOL, identity);
    if (!pages.length) return;
    const count = Math.min(pages.length, Math.floor(Math.random() * 4) + 2);
    const chosen = pages.slice().sort(function () { return Math.random() - 0.5; }).slice(0, count);
    chosen.forEach(function (path) {
        get(path, jar);
        sleep(Math.random() * 2 + 1);
    });
}

// login_test: one account, 10 login cycles per iteration.
export function loginSanityCheck() {
    const identity = members[0];
    let ok = 0;
    for (let c = 0; c < 10; c++) {
        if (signIn(identity, new http.CookieJar())) ok++;
        else loginErrors.add(1);
        if (c < 9) sleep(0.5);
    }
    console.log(`login sanity: ${ok}/10 passed for ${identity.email}`);
}

// page_speed: log in once (retrying across a rate-limit window), then loop every page
// on that held session until SAMPLE_MINUTES (default 5.5) elapses.
export function pageSpeedCheck() {
    const identity = member();
    const jar = new http.CookieJar();
    let ready = false;
    for (let attempt = 0; attempt < 8 && !ready; attempt++) {
        ready = signIn(identity, jar);
        if (!ready) sleep(20);
    }
    if (!ready) { loginErrors.add(1); return; }
    const pages = pagesFor(cfg, POOL, identity);
    const endAt = Date.now() + SAMPLE_WINDOW_MS;
    while (pages.length && Date.now() < endAt) {
        for (let i = 0; i < pages.length && Date.now() < endAt; i++) {
            get(pages[i], jar);
            sleep(Math.random() * 0.4 + 0.3);
        }
    }
}
