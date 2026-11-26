// One login per account (or LOADTEST_ACCOUNT), logging every step. For diagnosing a
// login without spending a full run against the environment's rate limit.
import http from 'k6/http';
import { Rate } from 'k6/metrics';
import { loadConfig, accountIdentities } from './lib/config.js';
import { login } from './lib/login.js';

export const options = {
    vus: 1,
    iterations: 1,
    thresholds: { login_failures: ['rate==0'] },
};

const cfg = loadConfig();
const loginFailures = new Rate('login_failures');

export default function () {
    const names = __ENV.LOADTEST_ACCOUNT ? [__ENV.LOADTEST_ACCOUNT] : Object.keys(cfg.accounts);
    names.forEach(function (name) {
        let result;
        let who = '';
        try {
            const identity = accountIdentities(cfg, name)[0];
            who = ` (${identity.email})`;
            console.log(`login ${name}${who} at ${cfg.baseUrl}`);
            result = login(cfg, name, identity, new http.CookieJar());
        } catch (e) {
            result = { ok: false, reason: e.message };
        }
        loginFailures.add(!result.ok);
        console.log(result.ok ? `LOGIN ${name} OK${who}` : `LOGIN ${name} FAILED: ${result.reason}`);
    });
}
