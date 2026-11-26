#!/usr/bin/env python3
"""
Per-page latency from a k6 requests.csv (k6 --out csv=...).

Groups successful GET page loads by route, with numeric id segments collapsed to
":id", and reports n / p50 / p95 / p99 / avg / max in milliseconds, slowest p95 first.
Streams the CSV, so 100 MB+ files are fine.

Rows are classified by the k6 tags the load-testing scripts set (extra_tags column):
  phase=login, phase=setup   excluded: logging in or finding floors is not a page measurement
  kind=static     reported as "(floor) static"  - network / CDN floor, no PHP
  kind=notfound   reported as "(floor) 404"     - PHP bootstrap floor; 404 is its success
Any other row counts as a sample only when its status is 200; anything else (a 302 to
login, a 429, a 500) counts as an error for that route, never as a fast page.

Usage:
    python3 -I analyze_pages.py requests.csv [--metric http_req_waiting|http_req_duration]
                                [--start EPOCH] [--end EPOCH] [--out pages.csv] [--label NAME]
"""

import argparse
import csv
import os
import re
import sys

csv.field_size_limit(10 * 1024 * 1024)

ID_SEGMENT = re.compile(r'/\d+(?=/|$)')
FIELDS = ['route', 'n', 'errors', 'p50', 'p95', 'p99', 'avg', 'max']


def normalize_route(url):
    path = re.sub(r'^https?://[^/]+', '', url)
    path = path.split('?', 1)[0].rstrip('/') or '/'
    return ID_SEGMENT.sub('/:id', path)


def parse_tags(raw):
    tags = {}
    for part in (raw or '').split('&'):
        if '=' in part:
            k, v = part.split('=', 1)
            tags[k] = v
    return tags


def percentile(sorted_values, pct):
    """Linear-interpolated percentile on a sorted list."""
    if not sorted_values:
        return 0.0
    rank = pct / 100.0 * (len(sorted_values) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (rank - lo)


def classify(row):
    """Return (route, is_success) or None when the row is not a page measurement."""
    tags = parse_tags(row.get('extra_tags'))
    if tags.get('phase') in ('login', 'setup'):
        return None
    status = row.get('status', '')
    kind = tags.get('kind')
    if kind == 'static':
        return '(floor) static', status == '200'
    if kind == 'notfound':
        return '(floor) 404', status == '404'
    return normalize_route(row.get('url', '')), status == '200'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('csv_path')
    parser.add_argument('--label', default=None)
    parser.add_argument('--out', default=None)
    parser.add_argument('--start', type=int, default=None)
    parser.add_argument('--end', type=int, default=None)
    # http_req_waiting is server time to first byte, network excluded: use it to compare
    # runs from different days or networks. http_req_duration includes connect and
    # transfer, which is what a user under load experiences.
    parser.add_argument('--metric', default='http_req_waiting',
                        choices=['http_req_duration', 'http_req_waiting'])
    args = parser.parse_args()

    if not os.path.exists(args.csv_path):
        print('Error: {} not found'.format(args.csv_path), file=sys.stderr)
        return 1

    label = args.label or os.path.basename(os.path.dirname(os.path.abspath(args.csv_path)))
    samples = {}
    errors = {}

    with open(args.csv_path, 'r', encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f):
            if row.get('metric_name') != args.metric or row.get('method') != 'GET':
                continue
            if args.start or args.end:
                try:
                    ts = int(row.get('timestamp'))
                except (TypeError, ValueError):
                    continue
                if (args.start and ts < args.start) or (args.end and ts > args.end):
                    continue
            got = classify(row)
            if got is None:
                continue
            route, ok = got
            samples.setdefault(route, [])
            if ok:
                try:
                    samples[route].append(float(row['metric_value']))
                except (KeyError, ValueError):
                    continue
            else:
                errors[route] = errors.get(route, 0) + 1

    if not samples:
        print('No GET {} rows matched (check the file and time window).'.format(args.metric),
              file=sys.stderr)
        return 1

    # A page with no successful sample has no latency at all: its percentiles are left
    # empty (n/a), never 0, so it cannot read as a fast page or a 100% improvement.
    rows = []
    for route, vals in samples.items():
        vals.sort()
        has = bool(vals)
        rows.append({
            'route': route,
            'n': len(vals),
            'errors': errors.get(route, 0),
            'p50': percentile(vals, 50) if has else None,
            'p95': percentile(vals, 95) if has else None,
            'p99': percentile(vals, 99) if has else None,
            'avg': sum(vals) / len(vals) if has else None,
            'max': vals[-1] if has else None,
        })
    # Pages with no successful samples first: they are the ones to look at.
    rows.sort(key=lambda r: (r['n'] == 0, r['p95'] or 0.0), reverse=True)

    kind = ('server time to first byte, network excluded' if args.metric == 'http_req_waiting'
            else 'total, network included')
    print('\n## Per-page latency: {}'.format(label))
    print('_(initial GET only; {} ({}); {} samples across {} pages)_\n'.format(
        args.metric, kind, sum(r['n'] for r in rows), len(rows)))
    print('| Page | n | p50 (ms) | p95 (ms) | p99 (ms) | avg (ms) | max (ms) | errors |')
    print('| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')
    def ms(v):
        return 'n/a' if v is None else '{:.0f}'.format(v)

    for r in rows:
        print('| `{}` | {} | {} | {} | {} | {} | {} | {} |'.format(
            r['route'], r['n'], ms(r['p50']), ms(r['p95']), ms(r['p99']), ms(r['avg']),
            ms(r['max']), r['errors']))
    print('\nFloors: `(floor) static` is network/CDN cost with no PHP; `(floor) 404` is the '
          'fixed cost of booting the app. errors = non-success statuses (302, 429, 5xx...).\n')

    if args.out:
        with open(args.out, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: ('{:.3f}'.format(v) if isinstance(v, float)
                                     else '' if v is None else v)
                                 for k, v in r.items()})
    return 0


if __name__ == '__main__':
    sys.exit(main())
