#!/usr/bin/env python3
"""
Compare two per-page CSVs from analyze_pages.py (before vs after).

Joins on route and reports p50 and p95 absolute and percent deltas. Negative = faster.
Pages present in only one run are listed separately rather than silently dropped.

Usage:
    python3 -I compare_pages.py before_pages.csv after_pages.csv [--affected "/a,/b/:id"]
"""

import argparse
import csv
import os
import sys


def load(path):
    with open(path, newline='', encoding='utf-8') as f:
        return {r['route']: r for r in csv.DictReader(f)}


def sampled(row):
    return row.get('p50', '') != '' and int(row.get('n') or 0) > 0


def run_name(path):
    # The run folder's name, never the absolute path: compare.md is committed.
    return os.path.basename(os.path.dirname(os.path.abspath(path))) or os.path.basename(path)


def delta(before, after):
    d = after - before
    pct = (d / before * 100.0) if before else 0.0
    return '{:+.0f}'.format(d), '{:+.0f}%'.format(pct)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('before')
    parser.add_argument('after')
    parser.add_argument('--affected', default='',
                        help='comma-separated routes a change was meant to affect; flagged with *')
    args = parser.parse_args()

    before, after = load(args.before), load(args.after)
    affected = {r.strip() for r in args.affected.split(',') if r.strip()}
    shared = [r for r in after if r in before]
    # A page with no successful sample on either side has no latency to compare.
    empty = [r for r in shared if not sampled(before[r]) or not sampled(after[r])]
    common = [r for r in shared if r not in empty]
    common.sort(key=lambda r: float(after[r]['p95']), reverse=True)

    print('\n## Before vs after')
    print('_before: {}_  \n_after: {}_\n'.format(run_name(args.before), run_name(args.after)))
    print('| Page | p50 before | p50 after | Δp50 | Δp50 % | p95 before | p95 after | Δp95 | Δp95 % |')
    print('| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')
    for route in common:
        b, a = before[route], after[route]
        b50, a50, b95, a95 = (float(b['p50']), float(a['p50']), float(b['p95']), float(a['p95']))
        d50, p50 = delta(b50, a50)
        d95, p95 = delta(b95, a95)
        flag = ' *' if route in affected else ''
        print('| `{}`{} | {:.0f} | {:.0f} | {} | {} | {:.0f} | {:.0f} | {} | {} |'.format(
            route, flag, b50, a50, d50, p50, b95, a95, d95, p95))

    for route in empty:
        side = 'before' if not sampled(before[route]) else 'after'
        if not sampled(before[route]) and not sampled(after[route]):
            side = 'either run'
        print('\nNo successful samples in {} for `{}` ({} errors before, {} after): '
              'not compared.'.format(side, route, before[route].get('errors', '?'),
                                    after[route].get('errors', '?')))

    only_before = sorted(set(before) - set(after))
    only_after = sorted(set(after) - set(before))
    if only_before:
        print('\nOnly in before: ' + ', '.join('`{}`'.format(r) for r in only_before))
    if only_after:
        print('\nOnly in after: ' + ', '.join('`{}`'.format(r) for r in only_after))
    if affected:
        print('\n`*` = page the change was meant to affect')
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
