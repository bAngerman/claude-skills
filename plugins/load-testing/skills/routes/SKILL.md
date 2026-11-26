---
name: routes
description: Work out with the user which pages and accounts to use for load testing one environment of this project, verify them, and save them as loadtest/environments/<env>.json. Only when the user explicitly invokes /load-testing:routes.
disable-model-invocation: true
---

# Load testing: routes

Build or edit the static page list that `/load-testing:probe` and `/load-testing:load-test`
read for one environment. This is the only command that writes it: the other two never
discover, scrape or guess pages.

Argument: the environment name (`local`, `staging`, `production`, ...). Ask if missing.

**Plugin root** is two directories above this skill's base directory (the "Base directory
for this skill" shown when it loaded). Run everything through
`<plugin root>/scripts/run.sh`. The environment-file schema and the custom-login contract
are in `<plugin root>/README.md`; read it before writing a file.

## Rules

- **Never ask for, type, print or store a password.** Passwords go in the project's `.env`
  and the user puts them there. You only name the keys.
- `.env` must be gitignored. Check with `git check-ignore -q .env` before telling the user
  to add keys; if it is not ignored, stop and say so.
- Record ids differ between environments. Never copy a detail page (`/orders/123`) from one
  environment's file into another's.
- If `loadtest/environments/<env>.json` already exists, edit it rather than starting over.

## Steps

### 1. Prerequisites

`command -v k6` (if missing: tell the user to run `brew install k6`) and `command -v python3`.
Then the `.env` check above.

### 2. The environment

Establish with the user:

- `base_url`.
- Basic auth in front of the site? If so `basic_auth_env`, a `.env` key holding `user:pass`.
- Known rate limits: requests per minute per IP, login limit, and whether the user's IP is
  exempt (`rate_limits.allowlisted`). For production without an exemption, keep
  `probe_pace_seconds` comfortably under the request limit (e.g. a limit of ~6 req/min/IP,
  so 10.5 s) and `login_gap_seconds` under the login limit (e.g. 5 logins/min means 50 s).
- For a local site with a self-signed certificate that k6 rejects, set
  `"insecure_skip_tls_verify": true`. Never on a remote environment.

### 3. The login

Read the project to find how each kind of account logs in:

| Finding | `login.type` |
|---|---|
| Filament panel with the stock `->login()` and no custom Login page | `filament` |
| A custom Filament Login page class (`->login(SomeLogin::class)`) that still uses the standard email + password form | `filament`, with `"component"` set to that class (e.g. `App\\Filament\\Pages\\Auth\\Login`) |
| Breeze, Jetstream or Fortify `/login` form | `form`, with `"success_path"` set to a page only a signed-in user gets a 200 on |
| Anything else (multi-step, OTP, extra fields) | `custom`: write `loadtest/login.js` to the contract in the README, using `ctx.lw` helpers |
| Google / SSO only | Not testable with a password. Ask whether a password login can be enabled for the test accounts on this environment; otherwise stop. |

Confirm the component name and the Livewire update endpoint on the real login page
(`curl -s <base_url><path> | grep -o 'wire:snapshot="[^"]*' | head`) rather than assuming
from the Filament version. Panels with separate login pages that do not share a session get a
`login` block per account.

### 4. Accounts

Agree the accounts with the user: one for each kind of user whose pages matter (admin,
customer, ...), plus for load testing a **pool** of seeded test accounts sharing one
password, each member with its own records where pages are per-user. Probes leave out the
pool named in `load_test.account`, so the probe needs its own single accounts (they may
reuse a pool member's email). Accounts with
two-factor authentication on cannot be used.

Key names: `LOADTEST_<ENV>_<ACCOUNT>_PASSWORD`, `LOADTEST_<ENV>_BASIC_AUTH` (upper case).
Add each key, commented and empty, to `.env.example` if the project has one. Then ask the
user to add the real values to `.env` and wait for them.

Check each account: `run.sh check-login <env> --account <name>`. It logs every step. A
`2fa` failure means that account cannot be used; a `no redirect` failure is usually a wrong
password or a rate limit.

### 5. Pages

Propose pages from the project's routes, grouped by account: the main list and dashboard
pages, the heaviest pages (reports, dashboards with charts), a couple of detail pages per
record type, and public pages with `"account": null`. Get the route list with
`php artisan route:list --json --except-vendor`, run inside the project's app container if it runs in Docker.

Detail pages need ids that exist **on this environment** and that the account can see: ask
the user, or have them read ids off the list pages. For a pool, put pages every member can
see under the pool account and per-member detail pages under that member's `pages`.

### 6. Verify

Write the file, then `run.sh verify <env>` (or `--account <name>` while iterating). Every
line should read `VERIFY 200`. A `302 -> .../login` means that account cannot see the page:
fix the account or drop the page. A 403/404 usually means an id from another environment.
Re-run until `VERIFY SUMMARY` shows `bad=0`. Verification is paced by `probe_pace_seconds`,
so on a rate-limited environment it is slow on purpose.

### 7. Finish

Add these lines to the project's `.gitignore` if they are missing:

```
loadtest/runs/**/requests.csv
loadtest/runs/**/console.log
```

Show the user the final environment file and what to commit (`loadtest/environments/<env>.json`,
`loadtest/login.js` if written, `.gitignore`, `.env.example`). Do not commit for them.
