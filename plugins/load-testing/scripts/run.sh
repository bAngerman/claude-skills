#!/usr/bin/env bash
# The single entry point the load-testing skills use to run k6.
#
#   run.sh check-login <env> [--account NAME]
#   run.sh verify      <env> [--account NAME]
#   run.sh probe       <env> [--minutes N] [--label TEXT]
#   run.sh load        <env> <profile> [--label TEXT]
#
# Run from anywhere inside the project. Reads loadtest/environments/<env>.json and the
# LOADTEST_* keys from the project's .env. Secrets reach k6 only through the process
# environment, never on a command line. The .env is parsed line by line and never
# sourced, so nothing in it is executed.
#
# probe and load write loadtest/runs/<env>/<YYYY-MM-DD-HHMM>-<probe|profile>[-label]/ and
# end with a line RUN_DIR=<absolute path>. The exit status is k6's: 0, 99 when a threshold
# failed (results still written), anything else when k6 could not run (no folder kept).
set -uo pipefail

PLUGIN="$(cd "$(dirname "$0")/.." && pwd)"
die() { echo "run.sh: $*" >&2; exit 1; }

MODE="${1:-}"; ENV_NAME="${2:-}"
[ -n "$MODE" ] && [ -n "$ENV_NAME" ] || die "usage: run.sh <check-login|verify|probe|load> <env> [...]"
shift 2

PROFILE=""
case "$MODE" in
  check-login) SCRIPT=check-login.js ;;
  verify)      SCRIPT=verify-routes.js ;;
  probe)       SCRIPT=probe.js ;;
  load)        SCRIPT=load.js
               PROFILE="${1:-}"
               case "$PROFILE" in ''|-*) die "load needs a profile: run.sh load <env> <profile>" ;; esac
               shift ;;
  *)           die "unknown mode '$MODE' (check-login, verify, probe, load)" ;;
esac

ACCOUNT=""; MINUTES=""; LABEL=""
while [ $# -gt 0 ]; do
  case "$1" in
    --account|--minutes|--label)
      [ $# -ge 2 ] && [ -n "$2" ] || die "$1 needs a value"
      case "$1" in
        --account) ACCOUNT="$2" ;;
        --minutes) MINUTES="$2" ;;
        --label)   LABEL="$2" ;;
      esac
      shift 2 ;;
    *) die "unknown option '$1'" ;;
  esac
done

# Chosen before .env is read: .env must never pick what gets executed.
K6="${LOADTEST_K6:-k6}"
PYTHON="${LOADTEST_PYTHON:-python3}"

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not inside a git repository"
ENV_FILE="$ROOT/loadtest/environments/$ENV_NAME.json"
[ -f "$ENV_FILE" ] || die "no environment file loadtest/environments/$ENV_NAME.json - run /load-testing:routes $ENV_NAME first"

# The .env: the worktree's own, else the main checkout's.
DOTENV="$ROOT/.env"
if [ ! -f "$DOTENV" ]; then
  common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
  [ -n "$common" ] && [ -f "$(dirname "$common")/.env" ] && DOTENV="$(dirname "$common")/.env"
fi

if [ -f "$DOTENV" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line#export }"
    case "$line" in LOADTEST_*=*) ;; *) continue ;; esac
    key="${line%%=*}"
    case "$key" in *[!A-Za-z0-9_]*|LOADTEST_K6|LOADTEST_PYTHON) continue ;; esac
    val="${line#*=}"
    val="${val%"${val##*[![:space:]]}"}"
    case "$val" in
      \"*\") val="${val#\"}"; val="${val%\"}" ;;
      \'*\') val="${val#\'}"; val="${val%\'}" ;;
    esac
    export "$key=$val"
  done < "$DOTENV"
fi

command -v "$K6" >/dev/null 2>&1 || die "k6 is not installed - run: brew install k6"

STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
cp -R "$PLUGIN/k6/." "$STAGE/"
[ -f "$ROOT/loadtest/login.js" ] && cp "$ROOT/loadtest/login.js" "$STAGE/custom-login.js"

export LOADTEST_ENV_FILE="$ENV_FILE" LOADTEST_ENV_NAME="$ENV_NAME" LOADTEST_MODE="$MODE"
export LOADTEST_PROFILE="$PROFILE" LOADTEST_ACCOUNT="$ACCOUNT" LOADTEST_MINUTES="$MINUTES"

K6_ARGS=(run --quiet)
insecure="$("$PYTHON" -I -c 'import json,sys; print(1 if json.load(open(sys.argv[1])).get("insecure_skip_tls_verify") else 0)' "$ENV_FILE" 2>/dev/null || echo 0)"
[ "$insecure" = 1 ] && K6_ARGS+=(--insecure-skip-tls-verify)

if [ "$MODE" = check-login ] || [ "$MODE" = verify ]; then
  "$K6" "${K6_ARGS[@]}" "$STAGE/$SCRIPT"
  exit $?
fi

# probe / load: a run folder, k6 output, then analysis.
RUNS="$ROOT/loadtest/runs/$ENV_NAME"
PREV=""
if [ "$MODE" = probe ] && [ -d "$RUNS" ]; then
  # Only probe folders (<date>-<HHMM>-probe[-label]); a load run labelled "probe..." has a
  # profile in that position and a different metric.
  for d in "$RUNS"/*; do
    case "$(basename "$d")" in
      [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9]-probe|\
      [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9]-probe-*) ;;
      *) continue ;;
    esac
    [ -f "$d/pages.csv" ] && PREV="$d"
  done
fi
slug="$(printf '%s' "$LABEL" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' | sed 's/^-*//; s/-*$//')"
name="$(date +%Y-%m-%d-%H%M)-$([ "$MODE" = probe ] && echo probe || echo "$PROFILE")${slug:+-$slug}"
RUN_DIR="$RUNS/$name"; n=2
while [ -e "$RUN_DIR" ]; do RUN_DIR="$RUNS/$name-$n"; n=$((n+1)); done
mkdir -p "$RUN_DIR"

"$K6" "${K6_ARGS[@]}" --summary-export "$RUN_DIR/stats.json" --out "csv=$RUN_DIR/requests.csv" \
  "$STAGE/$SCRIPT" 2>&1 | tee "$RUN_DIR/console.log"
k6_status=${PIPESTATUS[0]}
echo "K6_EXIT=$k6_status"
if [ ! -s "$RUN_DIR/stats.json" ]; then
  rm -rf "$RUN_DIR"
  echo "run.sh: k6 produced no results (exit $k6_status); nothing was written" >&2
  exit "$k6_status"
fi

metric=http_req_duration; [ "$MODE" = probe ] && metric=http_req_waiting
if [ -s "$RUN_DIR/requests.csv" ]; then
  "$PYTHON" -I "$PLUGIN/analysis/analyze_pages.py" "$RUN_DIR/requests.csv" --metric "$metric" \
    --label "$ENV_NAME $(basename "$RUN_DIR")" --out "$RUN_DIR/pages.csv" > "$RUN_DIR/pages.md" \
    || echo "run.sh: analysis found no page samples" >&2
fi
[ -s "$RUN_DIR/stats.json" ] && "$PYTHON" -I "$PLUGIN/analysis/run_facts.py" "$RUN_DIR/stats.json" > "$RUN_DIR/facts.json"
if [ -n "$PREV" ] && [ -s "$RUN_DIR/pages.csv" ]; then
  "$PYTHON" -I "$PLUGIN/analysis/compare_pages.py" "$PREV/pages.csv" "$RUN_DIR/pages.csv" > "$RUN_DIR/compare.md"
fi
echo "RUN_DIR=$RUN_DIR"
# k6 exits 99 when a threshold failed; the results are still complete and analysed.
exit "$k6_status"
