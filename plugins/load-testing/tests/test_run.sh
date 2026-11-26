#!/usr/bin/env bash
# Tests for scripts/run.sh using a fake k6 that records its argv and environment.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
RUN="$HERE/../scripts/run.sh"
FIX="$HERE/fixtures"
fails=0; checks=0
ok()   { checks=$((checks+1)); }
bad()  { checks=$((checks+1)); fails=$((fails+1)); echo "FAIL: $1"; }
expect_in()     { if grep -qF -- "$2" "$3"; then ok; else bad "$1 (missing '$2' in $(basename "$3"))"; fi; }
expect_not_in() { if grep -qF -- "$2" "$3"; then bad "$1 (found '$2' in $(basename "$3"))"; else ok; fi; }

WORK="$(cd "$(mktemp -d)" && pwd -P)"; trap 'rm -rf "$WORK"' EXIT
CANARY="$WORK/canary"

# Fake k6: records argv and env, writes the files run.sh asks for.
cat > "$WORK/k6" <<FAKE
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$WORK/argv"
[ -n "\${FAKE_K6_FAIL:-}" ] && { echo "init error: unknown profile"; exit 107; }
env > "$WORK/env"
script="\${@: -1}"
cp "\$script" "$WORK/script-used"
[ -f "\$(dirname "\$script")/custom-login.js" ] && cp "\$(dirname "\$script")/custom-login.js" "$WORK/custom-used"
for a in "\$@"; do
  case "\$a" in
    csv=*) cp "$FIX/requests.csv" "\${a#csv=}" ;;
  esac
done
prev=""
for a in "\$@"; do
  [ "\$prev" = "--summary-export" ] && echo '{"metrics":{"checks":{"passes":3,"fails":0,"value":1}}}' > "\$a"
  prev="\$a"
done
echo "fake k6 ran"
FAKE
chmod +x "$WORK/k6"
export LOADTEST_K6="$WORK/k6"

P="$WORK/project"; mkdir -p "$P/loadtest/environments" "$P/sub"
git -C "$P" init -q
echo '{"name":"local","base_url":"https://x.test","accounts":{},"pages":[]}' > "$P/loadtest/environments/local.json"
cat > "$P/.env" <<ENV
APP_NAME=Demo
APP_KEY=\$(touch $CANARY)
LOADTEST_LOCAL_ADMIN_PASSWORD="p@ss word"
export LOADTEST_LOCAL_BASIC_AUTH=u:p=x
LOADTEST_LOCAL_SINGLE='single quoted'
# LOADTEST_COMMENTED=1
ENV

# 1. verify: secrets reach k6 through the environment, never argv
(cd "$P/sub" && "$RUN" verify local > "$WORK/out" 2>&1); rc=$?
[ $rc -eq 0 ] && ok || bad "verify exits 0 (got $rc): $(cat "$WORK/out")"
expect_in "double-quoted value unquoted" 'LOADTEST_LOCAL_ADMIN_PASSWORD=p@ss word' "$WORK/env"
expect_in "export prefix stripped, = kept" 'LOADTEST_LOCAL_BASIC_AUTH=u:p=x' "$WORK/env"
expect_in "single-quoted value unquoted" 'LOADTEST_LOCAL_SINGLE=single quoted' "$WORK/env"
expect_not_in "non-LOADTEST key not exported" 'APP_NAME=' "$WORK/env"
expect_not_in "commented key not exported" 'LOADTEST_COMMENTED' "$WORK/env"
[ -e "$CANARY" ] && bad ".env value was executed" || ok
expect_not_in "secret not on argv" 'p@ss word' "$WORK/argv"
expect_not_in "basic auth not on argv" 'u:p=x' "$WORK/argv"
expect_in "env file path passed" "LOADTEST_ENV_FILE=$P/loadtest/environments/local.json" "$WORK/env"
expect_in "mode passed" 'LOADTEST_MODE=verify' "$WORK/env"
expect_in "verify uses verify-routes.js" 'verify-routes' "$WORK/argv"
expect_in "stub custom login staged" 'loadtest/login.js is missing' "$WORK/custom-used"

# 2. missing environment file is named
(cd "$P" && "$RUN" verify staging > "$WORK/out" 2>&1); rc=$?
[ $rc -ne 0 ] && ok || bad "missing env file exits non-zero"
expect_in "missing env file named" 'loadtest/environments/staging.json' "$WORK/out"

# 3. project custom login replaces the stub
echo 'export function login() { return { ok: true, reason: "PROJECT-LOGIN" }; }' > "$P/loadtest/login.js"
(cd "$P" && "$RUN" check-login local --account admin > "$WORK/out" 2>&1)
expect_in "project login.js staged" 'PROJECT-LOGIN' "$WORK/custom-used"
expect_in "account passed" 'LOADTEST_ACCOUNT=admin' "$WORK/env"

# 4. probe creates a run folder with analysis, and compares with the previous probe
(cd "$P" && "$RUN" probe local --minutes 1 --label "First Run" > "$WORK/out" 2>&1); rc=$?
[ $rc -eq 0 ] && ok || bad "probe exits 0 (got $rc): $(tail -5 "$WORK/out")"
dir1="$(sed -n 's/^RUN_DIR=//p' "$WORK/out" | tail -1)"
case "$dir1" in "$P/loadtest/runs/local/"*-probe-first-run) ok ;; *) bad "run dir name: '$dir1'";; esac
for f in stats.json requests.csv console.log pages.csv pages.md facts.json; do
  [ -s "$dir1/$f" ] && ok || bad "probe wrote $f"
done
expect_in "probe uses waiting metric" 'http_req_waiting' "$dir1/pages.md"
expect_in "minutes passed" 'LOADTEST_MINUTES=1' "$WORK/env"
[ -e "$dir1/compare.md" ] && bad "first probe has nothing to compare with" || ok
(cd "$P" && "$RUN" probe local --minutes 1 > "$WORK/out" 2>&1)
dir2="$(sed -n 's/^RUN_DIR=//p' "$WORK/out" | tail -1)"
[ "$dir2" != "$dir1" ] && ok || bad "second probe gets its own folder"
[ -s "$dir2/compare.md" ] && ok || bad "second probe writes compare.md"
expect_in "compare names the earlier run" "$(basename "$dir1")" "$dir2/compare.md"

# 5. load needs a profile and uses the duration metric
(cd "$P" && "$RUN" load local > "$WORK/out" 2>&1); rc=$?
[ $rc -ne 0 ] && ok || bad "load without profile exits non-zero"
(cd "$P" && "$RUN" load local smoke > "$WORK/out" 2>&1); rc=$?
[ $rc -eq 0 ] && ok || bad "load smoke exits 0: $(tail -5 "$WORK/out")"
dir3="$(sed -n 's/^RUN_DIR=//p' "$WORK/out" | tail -1)"
case "$dir3" in *-smoke) ok ;; *) bad "load run dir name: '$dir3'";; esac
expect_in "profile passed" 'LOADTEST_PROFILE=smoke' "$WORK/env"
expect_in "load uses duration metric" 'http_req_duration' "$dir3/pages.md"

# 6. k6 failing before it starts: exit code passed through, no empty run folder left
before="$(ls "$P/loadtest/runs/local" | wc -l)"
(cd "$P" && FAKE_K6_FAIL=1 "$RUN" load local bogus > "$WORK/out" 2>&1); rc=$?
[ $rc -eq 107 ] && ok || bad "k6 exit code passed through (got $rc)"
after="$(ls "$P/loadtest/runs/local" | wc -l)"
[ "$before" = "$after" ] && ok || bad "failed run left an empty folder"
expect_not_in "no RUN_DIR for a run that never started" 'RUN_DIR=' "$WORK/out"

# 7. an option with no value fails fast instead of looping
(cd "$P" && "$RUN" verify local --account > "$WORK/out" 2>&1) & pid=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 $pid 2>/dev/null || break; sleep 0.3; done
if kill -0 $pid 2>/dev/null; then pkill -f "$RUN verify local --account"; kill $pid; bad "trailing --account still running after 3s"; else
  wait $pid; rc=$?; [ $rc -ne 0 ] && ok || bad "trailing --account exits non-zero"
  expect_in "trailing option named" '--account' "$WORK/out"
fi

# 8. .env cannot choose the k6 or python binary
printf 'LOADTEST_K6=/bin/echo\nLOADTEST_PYTHON=/bin/echo\n' >> "$P/.env"
rm -f "$WORK/argv"
(cd "$P" && "$RUN" verify local > "$WORK/out" 2>&1)
[ -s "$WORK/argv" ] && ok || bad ".env LOADTEST_K6 replaced the k6 binary"
expect_not_in ".env binary keys not exported" 'LOADTEST_PYTHON=/bin/echo' "$WORK/env"

# 9. a load run whose label contains "probe" is never a probe baseline
(cd "$P" && "$RUN" load local smoke --label probe-check > "$WORK/out" 2>&1)
loaddir="$(sed -n 's/^RUN_DIR=//p' "$WORK/out" | tail -1)"
(cd "$P" && "$RUN" probe local --minutes 1 > "$WORK/out" 2>&1)
dir4="$(sed -n 's/^RUN_DIR=//p' "$WORK/out" | tail -1)"
expect_not_in "load run not used as probe baseline" "$(basename "$loaddir")" "$dir4/compare.md"
expect_in "latest probe used as baseline" "$(basename "$dir2")" "$dir4/compare.md"

# 10. unknown mode
(cd "$P" && "$RUN" explode local > "$WORK/out" 2>&1); rc=$?
[ $rc -ne 0 ] && ok || bad "unknown mode exits non-zero"

echo "run.sh tests: $checks checks, $fails failed"
[ $fails -eq 0 ]
