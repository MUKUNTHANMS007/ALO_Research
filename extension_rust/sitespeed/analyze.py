"""Summarizes the sitespeed.io comparison written by run.py.

Per run: LCP, FCP, TTFB, page load time, TBT, CLS, requests, transfer size, total page CPU and the extension's own CPU
(time attributed to chrome-extension:// scripts). Per site and condition the median over iterations is taken; the
conditions are then compared pairwise across sites (median difference, median relative change, Wilcoxon signed-rank).

Run with the project venv:  ..\\..\\.venv\\Scripts\\python.exe analyze.py"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

HERE = Path(__file__).resolve().parent
RESULTS = HERE / 'results'
METRICS = [('lcp', 'LCP (ms)'), ('fcp', 'FCP (ms)'), ('ttfb', 'TTFB (ms)'), ('load', 'Page load time (ms)'),
           ('tbt', 'Total blocking time (ms)'), ('cls', 'CLS'), ('requests', 'Requests'),
           ('transfer_kb', 'Transfer size (KB)'), ('page_cpu', 'Page CPU, all (ms)'), ('ext_cpu', 'Extension CPU (ms)')]
EXT_PARTS = []
PAIRS = [('rust', 'js'), ('js', 'none'), ('rust', 'none')]


def har_weights(har_path):
    """Requests and transferred KB per page in the HAR, in iteration order."""
    har = json.load(open(har_path, encoding='utf8'))['log']
    out = {}
    for p in har['pages']:
        out[p['id']] = [0, 0.0]
    for e in har['entries']:
        ref = e.get('pageref')
        if ref in out:
            out[ref][0] += 1
            out[ref][1] += max(e['response'].get('_transferSize', 0) or 0, 0) / 1024
    return [out[p['id']] for p in har['pages']]


def read_runs():
    rows = []
    for run_file in sorted(RESULTS.glob('*/*/pages/*/data/browsertime.run-*.json')):
        cond = run_file.parents[3].name
        site = run_file.parents[4].name
        it = int(run_file.stem.split('-')[-1])
        d = json.load(open(run_file, encoding='utf8'))
        t, gwv, cpu = d.get('timings', {}), d.get('googleWebVitals', {}) or {}, d.get('cpu', {}) or {}
        ext_urls = [u for u in cpu.get('urls', []) if u['url'].startswith('chrome-extension://')]
        ext = sum(u['value'] for u in ext_urls)
        for u in ext_urls:
            EXT_PARTS.append({'site': site, 'cond': cond, 'iter': it, 'file': u['url'].split('/', 3)[-1], 'ms': u['value']})
        rows.append({
            'site': site, 'cond': cond, 'iter': it,
            'lcp': gwv.get('largestContentfulPaint'), 'fcp': gwv.get('firstContentfulPaint'), 'ttfb': gwv.get('ttfb'),
            'load': (t.get('pageTimings') or {}).get('pageLoadTime'),
            'tbt': (cpu.get('longTasks') or {}).get('totalBlockingTime'), 'cls': gwv.get('cumulativeLayoutShift'),
            'page_cpu': sum((cpu.get('categories') or {}).values()) or None, 'ext_cpu': ext,
        })
        har = run_file.parent / 'browsertime.har'
        if har.exists():
            try:
                req, kb = har_weights(har)[it - 1]
                rows[-1].update(requests=req, transfer_kb=kb)
            except (IndexError, KeyError, ValueError):
                pass
    return pd.DataFrame(rows)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    runs = read_runs()
    runs.to_csv(HERE / 'runs.csv', index=False)
    per_site = runs.groupby(['site', 'cond']).median(numeric_only=True).drop(columns='iter')
    per_site.to_csv(HERE / 'per_site_medians.csv')
    wide = per_site.unstack('cond')
    complete = wide.dropna(how='any', subset=[('lcp', c) for c in ('none', 'js', 'rust')]).index
    print(f'{len(runs)} runs, {runs.site.nunique()} sites; {len(complete)} sites with LCP in all three conditions')
    parts = pd.DataFrame(EXT_PARTS)
    if not parts.empty:
        per_run = parts.groupby(['cond', 'file', 'site', 'iter']).ms.sum().unstack('file', fill_value=0).stack()
        print('\nExtension CPU by file (ms, median over all runs, 0 when the file did not run):')
        print(per_run.groupby(['cond', 'file']).median().round(1).to_string())
    print('\nMedian of per-site medians:')
    print(per_site.groupby('cond').median().reindex(['none', 'js', 'rust']).round(1).T.to_string())
    out = []
    for a, b in PAIRS:
        for m, label in METRICS:
            x, y = wide[(m, a)].loc[complete], wide[(m, b)].loc[complete]
            ok = x.notna() & y.notna()
            x, y = x[ok], y[ok]
            if len(x) < 5:
                continue
            diff = x - y
            rel = (diff / y.replace(0, np.nan)).dropna() * 100
            try:
                p = wilcoxon(x, y).pvalue if (diff != 0).any() else 1.0
            except ValueError:
                p = float('nan')
            out.append({'comparison': f'{a} vs {b}', 'metric': label, 'sites': len(x),
                        f'median {a}': x.median(), f'median {b}': y.median(),
                        'median diff': diff.median(), 'median rel %': rel.median() if len(rel) else np.nan,
                        f'{a} lower on': f'{int((diff < 0).sum())}/{len(x)}', 'wilcoxon p': p})
    res = pd.DataFrame(out)
    if res.empty:
        print('\nToo few complete sites for paired comparisons (need at least 5).')
        return
    res.to_csv(HERE / 'comparison.csv', index=False)
    for comp, g in res.groupby('comparison', sort=False):
        print(f'\n=== {comp} (negative diff = first is lower/faster) ===')
        print(g.drop(columns='comparison').dropna(axis=1, how='all').round(3).to_string(index=False))


if __name__ == '__main__':
    main()
