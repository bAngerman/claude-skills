---
name: load-test
description: Run a k6 load-test profile (smoke, aggressive, spike, limit_pushed, login_test, page_speed) against one environment of this project using its test-account pool, analyse per-page latency and write run notes. Only when the user explicitly invokes /load-testing:load-test.
disable-model-invocation: true
---

# Load testing: load test

Answers "how much load can this take, and where does it bend?" Runs against whatever
environment the user names, production included. There is no confirmation step: the user
chose the target by naming it.

Arguments: environment name and profile. Ask if either is missing.

| Profile | Shape | Use |
|---|---|---|
| `smoke` | 2 VUs, 20 s | Check the pipeline and logins before a real run |
| `login_test` | 1 VU, 5 min of login cycles | Login sanity under repetition |
| `page_speed` | 5 VUs (`PAGE_SPEED_VUS`), one held session each, every page for `SAMPLE_MINUTES` (5.5) | Clean per-page latency, not load |
| `aggressive` | ramps to 300 VUs over 17 min | Heavy sustained load |
| `spike` | 50 → 500 VUs in 10 s, held 2 min | Sudden traffic |
| `limit_pushed` | ramps to 1000 VUs over 20 min, no thresholds | Find the breaking point |

**Plugin root** is two directories above this skill's base directory. Run through
`<plugin root>/scripts/run.sh`.

## Steps

1. `loadtest/environments/<env>.json` must exist with `load_test.account` naming a pool;
   if not, point the user at `/load-testing:routes <env>`.
2. Ask what is being tested (a release, a server size, a config change), in a sentence.
3. If `rate_limits.allowlisted` is not `true`, tell the user in one line that results will
   likely be throttled (429s) unless their IP is exempt, then go ahead: it is their call.
4. Run it in the background:

   ```bash
   <plugin root>/scripts/run.sh load <env> <profile> --label <label>
   ```

   The start line is `LOAD <env> <url> profile=… peak_vus=… pool=… allowlisted=…`; the last
   line is `RUN_DIR=<path>`. Exit status 99 means a threshold failed: the results are still
   complete and are analysed. Any other non-zero status means k6 could not run; report its
   error.
5. Read `facts.json`, `pages.md` and `stats.json` (thresholds) from the run folder. For
   where latency bent, re-run the analysis on a time window, e.g. the low-VU ramp versus
   the peak hold:

   ```bash
   python3 -I <plugin root>/analysis/analyze_pages.py <RUN_DIR>/requests.csv \
     --metric http_req_duration --start <epoch> --end <epoch>
   ```

   (Stage boundaries follow from the start time in `console.log` and the profile stages.)
6. Write `RUN-NOTES.md` in the run folder: what was tested, environment and profile, peak
   VUs, thresholds passed or failed, error rate and 429s, the slowest pages at peak, where
   latency started to climb, and a plain verdict. If `facts.json` says `compromised`, lead
   with that: the numbers describe the rate limiter or failed logins, not capacity.
7. Report the verdict and the folder. Committing is the user's to do.
