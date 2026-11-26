// Checks a page list once: logs each account in (each pool member that has its own
// pages, else the account's first identity), GETs each of its pages once without
// following redirects, and reports status and time. A 302 means that account cannot
// see the page (usually a redirect to login). Used by /load-testing:routes.
import http from 'k6/http';
import { sleep } from 'k6';
import { Counter } from 'k6/metrics';
import { loadConfig, accountIdentities, pagesFor, publicPages, pageTag } from './lib/config.js';
import { login } from './lib/login.js';

export const options = {
    vus: 1,
    iterations: 1,
    thresholds: { bad_status: ['count==0'] },
};

const cfg = loadConfig();
const badStatus = new Counter('bad_status');
const pace = Number(cfg.rateLimits.probe_pace_seconds || 1);
const loginGap = Number(cfg.rateLimits.login_gap_seconds || 0);

function visit(label, path, jar, acct) {
    const res = http.get(cfg.baseUrl + path, {
        jar: jar, headers: cfg.headers, redirects: 0,
        tags: { page: pageTag(path), acct: acct, kind: 'page', phase: 'verify' },
    });
    const where = res.status >= 300 && res.status < 400 ? ` -> ${res.headers.Location || ''}` : '';
    console.log(`VERIFY ${res.status} ${Math.round(res.timings.waiting)}ms ${label} ${path}${where}`);
    sleep(pace);
    return res.status === 200;
}

export default function () {
    badStatus.add(0);
    let ok = 0, bad = 0;
    function tally(good) { if (good) { ok++; } else { bad++; badStatus.add(1); } }

    const names = __ENV.LOADTEST_ACCOUNT ? [__ENV.LOADTEST_ACCOUNT] : Object.keys(cfg.accounts);
    let first = true;
    names.forEach(function (name) {
        let identities;
        try {
            identities = accountIdentities(cfg, name);
        } catch (e) {
            console.log(`VERIFY LOGIN FAILED ${name}: ${e.message}`);
            tally(false);
            return;
        }
        const own = identities.filter(function (i) { return i.pages.length > 0; });
        const targets = own.length ? own : [identities[0]];
        targets.forEach(function (identity) {
            const label = own.length ? `${name}:${identity.email}` : name;
            if (!first) sleep(loginGap);
            first = false;
            const jar = new http.CookieJar();
            const result = login(cfg, name, identity, jar);
            if (!result.ok) {
                console.log(`VERIFY LOGIN FAILED ${label}: ${result.reason}`);
                tally(false);
                return;
            }
            pagesFor(cfg, name, identity).forEach(function (path) {
                tally(visit(label, path, jar, name));
            });
        });
    });

    if (!__ENV.LOADTEST_ACCOUNT) {
        publicPages(cfg).forEach(function (path) {
            tally(visit('-', path, new http.CookieJar(), 'none'));
        });
    }
    console.log(`VERIFY SUMMARY ok=${ok} bad=${bad}`);
}
