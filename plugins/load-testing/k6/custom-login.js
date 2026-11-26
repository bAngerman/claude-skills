// Placeholder for a project's custom login. scripts/run.sh replaces this file with the
// project's loadtest/login.js when one exists. See the plugin README for the contract.
export function login(http, ctx) {
    return { ok: false, reason: 'no custom login: loadtest/login.js is missing' };
}
