---
name: probe
description: Run a paced, low-volume probe of one environment (p50/p95 per page with network and PHP floors), compare it with that environment's previous probe, and write run notes. Safe against production. Only when the user explicitly invokes /load-testing:probe.
disable-model-invocation: true
---

# Load testing: probe

Answers "did this change make the site slower?" One account session per account, one
request every `probe_pace_seconds`, shuffled rounds, plus two floors in every round:

- `(floor) static`: a built CSS file, no PHP. Network and CDN cost.
- `(floor) 404`: a bare 404. The fixed cost of booting the app on every request.

If pages and the 404 floor move together, the change is per-request (OPcache, a database
connection, an agent like Nightwatch). If only some pages move, it is in those pages.

Arguments: environment name, optional `--minutes N` (default 30; 60 gives steadier p95
on a slow pace), optional `--label text`.

**Plugin root** is two directories above this skill's base directory. Run through
`<plugin root>/scripts/run.sh`.

## Steps

1. `loadtest/environments/<env>.json` must exist; if not, point the user at
   `/load-testing:routes <env>`.
2. Ask the user what changed since the last probe (deploy, server size, config), in a
   sentence. It goes in the notes.
3. Run it in the background (it waits ~65 s for the rate-limit window first, then runs
   the full duration):

   ```bash
   <plugin root>/scripts/run.sh probe <env> --minutes <N> --label <label>
   ```

   The first output line is `PROBE <env> <url> minutes=… pace=… allowlisted=…`. The last
   line is `RUN_DIR=<path>`. The exit status is k6's.
4. Read from the run folder: `facts.json`, `pages.md`, and `compare.md` (present when an
   earlier probe of this environment exists). Skim `console.log` for 429 and status
   warnings. Never print or quote the `.env`.
5. Write `RUN-NOTES.md` in the run folder:

   ```markdown
   # Probe — <env> (<base_url>) — <date> <start>–<end> <timezone>

   **What changed:** <the user's sentence>
   **Method:** probe, <minutes> min, pace <s>s, <rounds> rounds, accounts <names>.
   <checks passed>/<total> checks, <n> x 429, <n> bad statuses.
   **Compared with:** <previous run folder name, or "first probe of this environment: this is the baseline">

   **Result: <IMPROVEMENT | REGRESSION | NO CHANGE | INCONCLUSIVE>.** <two or three sentences:
   what moved, by how much (p50 http_req_waiting), and what the floors say about where.>

   <the comparison table, or the pages table for a first run>

   **Cause:** <only what the data shows. Name candidates as candidates.>
   ```

   - If `facts.json` says `compromised`, say so first and make the verdict INCONCLUSIVE:
     a rate-limited or failed-login run measures the throttle, not the site.
   - Name every page with errors. A page shown as `n/a` had no successful request (often
     a 302 to login: an expired session or an id that no longer exists); `compare.md` lists
     such pages under "No successful samples" instead of comparing them. Never read one as
     faster.
   - Judge on p50; treat p95 from fewer than ~15 samples per page as noisy.
   - Within about ±10% on p50 with the floors steady is NO CHANGE.
6. Tell the user the verdict in a few lines and where the folder is. Committing the run
   folder (everything except `requests.csv` and `console.log`, which are gitignored) is
   theirs to do; it is how teammates get the baseline.
