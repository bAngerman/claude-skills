// Reads loadtest/environments/<env>.json (path in LOADTEST_ENV_FILE) and resolves
// credentials from the process environment. Must be called from k6's init context.
import encoding from 'k6/encoding';

export function loadConfig() {
    const path = __ENV.LOADTEST_ENV_FILE;
    if (!path) throw new Error('LOADTEST_ENV_FILE is not set - run k6 through scripts/run.sh');
    const raw = JSON.parse(open(path));
    if (!raw.base_url) throw new Error(`${path}: base_url is missing`);
    const accounts = raw.accounts || {};
    const pages = raw.pages || [];
    pages.forEach(function (p) {
        if (p.account !== null && p.account !== undefined && !accounts[p.account]) {
            throw new Error(`${path}: page ${p.path} names account '${p.account}', which is not defined`);
        }
    });
    const headers = {};
    if (raw.basic_auth_env) {
        const cred = __ENV[raw.basic_auth_env];
        if (!cred) throw new Error(`basic auth key ${raw.basic_auth_env} is not set in .env`);
        headers.Authorization = 'Basic ' + encoding.b64encode(cred);
    }
    return {
        name: raw.name || __ENV.LOADTEST_ENV_NAME,
        baseUrl: raw.base_url.replace(/\/+$/, ''),
        login: raw.login || null,
        headers: headers,
        rateLimits: raw.rate_limits || {},
        floor: raw.floor || {},
        accounts: accounts,
        pages: pages,
        loadTest: raw.load_test || {},
    };
}

export function accountLogin(cfg, name) {
    const acc = cfg.accounts[name];
    if (!acc) throw new Error(`no account named '${name}' in the environment file`);
    const block = acc.login || cfg.login;
    if (!block || !block.type) throw new Error(`account '${name}' has no login (set "login" on the environment or the account)`);
    return block;
}

// One identity per person who logs in: a single account, or each member of a pool.
export function accountIdentities(cfg, name) {
    const acc = cfg.accounts[name];
    if (!acc) throw new Error(`no account named '${name}' in the environment file`);
    if (!acc.password_env) throw new Error(`account '${name}' has no password_env`);
    const password = __ENV[acc.password_env];
    if (password === undefined || password === '') {
        throw new Error(`password key ${acc.password_env} is not set in .env`);
    }
    if (acc.members) {
        return acc.members.map(function (m) {
            return { email: m.email, password: password, pages: m.pages || [] };
        });
    }
    if (!acc.email) throw new Error(`account '${name}' has neither email nor members`);
    return [{ email: acc.email, password: password, pages: [] }];
}

export function pagesFor(cfg, name, identity) {
    const shared = cfg.pages.filter(function (p) { return p.account === name; })
        .map(function (p) { return p.path; });
    const own = (identity && identity.pages) || [];
    return Array.from(new Set(shared.concat(own)));
}

export function publicPages(cfg) {
    return cfg.pages.filter(function (p) { return p.account === null || p.account === undefined; })
        .map(function (p) { return p.path; });
}

export function pageTag(path) {
    return path.split('?')[0].replace(/\/\d+(?=\/|$)/g, '/:id');
}

export function allowlisted(cfg) {
    return cfg.rateLimits.allowlisted === true;
}
