#!/usr/bin/env python3
"""
Facts about a run from k6's --summary-export JSON, for the run notes.

k6 omits a custom metric that never received a value, so an absent counter is zero.
A run is compromised when it was rate limited (429) or a login failed: its latency
numbers then describe throttling or missing sessions, not the site.

Usage: python3 -I run_facts.py stats.json
"""

import json
import sys


def count(metrics, name):
    m = metrics.get(name) or {}
    return int(m.get('count', 0))


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding='utf-8') as f:
        metrics = json.load(f).get('metrics', {})
    checks = metrics.get('checks') or {}
    # A k6 Rate exports passes = number of true values; login_failures adds true on failure.
    login_failures = int((metrics.get('login_failures') or {}).get('passes', 0)) + count(metrics, 'login_errors')
    facts = {
        'checks_passed': int(checks.get('passes', 0)),
        'checks_failed': int(checks.get('fails', 0)),
        'rate_limited_429': count(metrics, 'rate_limited_429'),
        'bad_status': count(metrics, 'bad_status'),
        'login_failures': login_failures,
    }
    facts['compromised'] = facts['rate_limited_429'] > 0 or facts['login_failures'] > 0
    print(json.dumps(facts, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
