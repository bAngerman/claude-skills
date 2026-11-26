# Load Testing

k6-based performance testing for a Laravel project and any of its environments
(local, staging, production).

## Install

```
/plugin install load-testing --marketplace bAngerman/claude-skills
```

That works in one step on Claude Code 2.1.275 or later. On older versions, add the
marketplace first:

```
/plugin marketplace add bAngerman/claude-skills
/plugin install load-testing@bangerman
```

| Command | What it answers |
|---|---|
| `/load-testing:routes <env>` | Which pages and accounts to use on that environment. Saves a static, verified list. The only command that writes it. |
| `/load-testing:probe <env>` | "Did this change make the site slower?" Paced, low-volume p50/p95 per page with network and PHP floors, compared with the environment's previous probe. Safe against production. |
| `/load-testing:load-test <env> <profile>` | "How much load can this take?" Ramped load from a pool of test accounts. No guard rails: it runs against whatever environment you name. |

All three run only when invoked.

## Prerequisites

- `brew install k6` (tested with k6 0.54).
- `python3` (the macOS one is fine; analysis is standard library only).
- Passwords in the project's `.env`, which must be gitignored.

## What lives in the project

```
loadtest/
  environments/<env>.json   committed, one per environment, no secrets
  login.js                  committed, only for a custom login
  runs/<env>/<YYYY-MM-DD-HHMM>-<probe|profile>[-label]/
    RUN-NOTES.md pages.csv pages.md compare.md facts.json stats.json   committed
    requests.csv console.log                                           gitignored
```

## Credentials

Only in `.env`, named by the environment file:

```
LOADTEST_PRODUCTION_ADMIN_PASSWORD=...
LOADTEST_PRODUCTION_BASIC_AUTH=user:pass        # only if the site is behind basic auth
LOADTEST_STAGING_LOADUSERS_PASSWORD=...         # one password for a pool of test accounts
```

`scripts/run.sh` reads only `LOADTEST_*` lines (it never sources `.env`) and hands them to
k6 through the process environment, so they never appear on a command line, in output or
in results. In a git worktree without its own `.env`, the main checkout's is used.

## Environment file

```json
{
  "name": "production",
  "base_url": "https://example.com",
  "basic_auth_env": "LOADTEST_PRODUCTION_BASIC_AUTH",
  "insecure_skip_tls_verify": false,
  "login": { "type": "filament", "path": "/admin/login" },
  "rate_limits": {
    "note": "nginx ~6 req/min/IP; logins 5/min/IP",
    "allowlisted": false,
    "probe_pace_seconds": 10.5,
    "login_gap_seconds": 50,
    "initial_wait_seconds": 65,
    "backoff_seconds": 30
  },
  "floor": { "static_asset": "auto", "not_found_path": "/zz-latency-probe-404" },
  "accounts": {
    "admin":    { "email": "tech@example.com", "password_env": "LOADTEST_PRODUCTION_ADMIN_PASSWORD" },
    "customer": { "email": "c@example.com", "password_env": "LOADTEST_PRODUCTION_CUSTOMER_PASSWORD",
                  "login": { "type": "form", "path": "/login", "success_path": "/dashboard" } },
    "loadusers": {
      "password_env": "LOADTEST_PRODUCTION_LOADUSERS_PASSWORD",
      "members": [
        { "email": "load+1@example.com", "pages": ["/app/orders/250032"] },
        { "email": "load+2@example.com", "pages": ["/app/orders/250040"] }
      ]
    }
  },
  "pages": [
    { "path": "/admin", "account": "admin" },
    { "path": "/admin/orders/250032", "account": "admin" },
    { "path": "/app/orders", "account": "loadusers" },
    { "path": "/", "account": null }
  ],
  "load_test": { "account": "loadusers" }
}
```

| Key | Meaning |
|---|---|
| `login` | Default login for every account; an account's own `login` overrides it. |
| `login.type` | `form` (Breeze/Jetstream/Fortify), `filament` (Livewire panel login), or `custom` (`loadtest/login.js`). |
| `login.success_path` | `form` only: a page that returns 200 only when signed in (default `/`). |
| `login.component` / `login.method` | `filament` only: the Login page's Livewire component name (default `Filament\Auth\Pages\Login`) and submit method (default `authenticate`). Set `component` when the panel uses a custom Login page class. |
| `accounts.*.email` / `members` | One account, or a pool of members sharing `password_env`. A member's `pages` are added to the pages listed for the pool. |
| `pages[].account` | Which account requests the page; `null` = no session. |
| `rate_limits.allowlisted` | Whether your IP is exempt from the environment's rate limits. Printed at the start of every run. |
| `rate_limits.*_seconds` | Probe pacing: one request every `probe_pace_seconds`; `login_gap_seconds` between logins; `initial_wait_seconds` before starting; `backoff_seconds` after a 429. Defaults 10.5 / 50 / 65 / 30. |
| `floor.static_asset` | `auto` finds the first `/build/assets/*.css` on `/` or a login page; or give a path. |
| `load_test.account` | The pool the load test spreads virtual users across: VU n uses member `(n - 1) % members`. Probes leave this account out (logging in every member would spend the login rate limit), so give probes their own accounts. |

## Custom login contract

`loadtest/login.js` in the project:

```js
export function login(http, ctx) {
    // ctx: { base, loginPath, login, email, password, jar, headers, tags, lw, verbose }
    // Use ctx.jar, ctx.headers and ctx.tags on every request.
    // ctx.lw: csrfToken(html), updateUri(html, base), findSnapshot(body, componentName),
    //         livewireHeaders(csrf, base, referer, extraHeaders), hasRedirect(body),
    //         responseSnapshots(body)
    return { ok: true, reason: 'ok' };   // ok only when the session is really signed in
}
```

`run.sh` stages it beside the plugin's k6 scripts for each run.

## Measurements

- Only the initial GET of each page is timed; deferred Livewire requests are not followed.
- Pages are grouped with numeric segments collapsed (`/orders/123` → `/orders/:id`).
- Probes report `http_req_waiting` (server time, network excluded) so runs from different
  days and networks compare; load tests report `http_req_duration`.
- Login and setup requests are excluded. A redirect, 429 or error counts against the page,
  never as a fast sample. Any 429 or failed login marks a run compromised in `facts.json`.

## Layout

| Path | What it is |
|---|---|
| `skills/{routes,probe,load-test}/SKILL.md` | the three commands |
| `scripts/run.sh` | the only way the skills start k6: modes `check-login`, `verify`, `probe`, `load` |
| `k6/lib/{config,livewire,login}.js` | environment file, Livewire helpers, login strategies |
| `k6/{check-login,verify-routes,probe,load}.js`, `k6/profiles.js` | the k6 scripts and load profiles |
| `analysis/{analyze_pages,compare_pages,run_facts}.py` | per-page tables, run-to-run comparison, run facts |
| `tests/` | `python3 -I -m unittest discover -s plugins/load-testing/tests` and `bash plugins/load-testing/tests/test_run.sh` |
