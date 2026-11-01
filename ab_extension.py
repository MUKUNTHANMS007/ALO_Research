"""Paired A/B test of the Chrome extension: the same pages loaded with and without it, cold cache, throttled network.

Run:  python ab_extension.py [--sites 24] [--networks Slow_3G,Fast_4G] [--out collected/ab_extension.csv]
Design (what earlier attempts got wrong): a site's two loads run back to back and alternate which goes first (the second
load is ~15% faster on fast links from warm DNS/CDN caches), failed loads are kept as failures, and the result is the
geometric mean of with/without load-time ratios with a bootstrap interval over sites. Sites are picked from the training
data: they loaded within the 90 s limit on Slow 3G, half with a high image share (where lazy-loading can matter), half low.
The extension is the one in extension/ (lazy images, deferred scripts, media preload, font preconnect). The API need not be
running (the extension's report to it just fails)."""
import argparse
import csv
import os
import tempfile
import time

import numpy as np
import pandas as pd
from playwright.sync_api import sync_playwright

from collect import NETWORK

EXT = os.path.abspath('extension')
FIELDS = ['url', 'network', 'condition', 'order', 'status', 'load_ms', 'bytes', 'requests', 'error']


def pick_sites(n, seed=0):
    d = pd.read_csv('collected/runs.csv')
    d = d[(d.variant == 'baseline') & (d.cpu_profile == 'cpu_1x') & (d.cache_state == 'cold') & (d.navigation_status == 'success')]
    s = d[d.network_profile == 'Slow_3G'].groupby('url').agg(t=('page_load_time_ms', 'median'), img=('image_bytes', 'median'),
                                                           tot=('total_network_bytes', 'median'))
    s = s[(s.t > 8000) & (s.t < 60000) & (s.tot > 300_000)]
    s['share'] = s.img / s.tot
    hi, lo = s[s.share >= 0.3], s[s.share < 0.15]
    rng = np.random.default_rng(seed)
    take = lambda x, k: list(x.index[rng.permutation(len(x))[:k]])
    return take(hi, n // 2) + take(lo, n - n // 2)


def load_once(ctx, url, net, timeout_ms=90000):
    page = ctx.new_page()
    try:
        cdp = ctx.new_cdp_session(page)
        cdp.send('Network.enable')
        cdp.send('Network.setCacheDisabled', {'cacheDisabled': True})
        n = NETWORK[net]
        if n:
            cdp.send('Network.emulateNetworkConditions', dict(offline=False, latency=n['latency'], downloadThroughput=n['down'],
                                                              uploadThroughput=n['up']))
        t0 = time.time()
        try:
            page.goto(url, wait_until='load', timeout=timeout_ms)
        except Exception as e:
            return dict(status='failed', load_ms='', bytes='', requests='', error=str(e).splitlines()[0][:100])
        page.wait_for_timeout(1500)
        m = page.evaluate("""() => { const n = performance.getEntriesByType('navigation')[0], r = performance.getEntriesByType('resource');
                                     return {load: n.loadEventEnd, bytes: n.transferSize + r.reduce((a, e) => a + e.transferSize, 0), req: r.length + 1}; }""")
        return dict(status='success', load_ms=round(m['load'], 1), bytes=m['bytes'], requests=m['req'], error='')
    finally:
        page.close()


def summarize(path):
    d = pd.read_csv(path)
    ok = d[d.status == 'success'].pivot_table(index=['url', 'network'], columns='condition', values='load_ms')
    ok = ok.dropna()
    ok['ratio'] = ok['with'] / ok['without']
    rng = np.random.default_rng(0)
    print(f'{len(d)} loads; failed {int((d.status != "success").sum())} ({d[d.status != "success"].groupby("condition").size().to_dict()})')
    for net, g in list(ok.groupby('network')) + [('all', ok)]:
        sites = g.index.get_level_values('url').unique()
        lr = np.log(g.ratio)
        boots = [np.exp(lr.groupby(level='url').mean().loc[rng.choice(sites, len(sites))].mean()) for _ in range(2000)]
        print(f'{net:12s} pairs {len(g):3d}  geometric mean with/without {np.exp(lr.mean()):.3f}  '
              f'95% CI [{np.percentile(boots, 2.5):.3f}, {np.percentile(boots, 97.5):.3f}]  faster in {(g.ratio < 1).mean():.0%}  '
              f'median load without {g["without"].median() / 1000:.1f} s, with {g["with"].median() / 1000:.1f} s')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sites', type=int, default=24)
    ap.add_argument('--networks', default='Slow_3G,Fast_4G')
    ap.add_argument('--out', default='collected/ab_extension.csv')
    ap.add_argument('--summarize', action='store_true', help='only print the summary of an existing --out file')
    a = ap.parse_args()
    if a.summarize:
        return summarize(a.out)
    urls = pick_sites(a.sites)
    nets = a.networks.split(',')
    done = set()
    if os.path.exists(a.out):
        done = {(r.url, r.network, r.condition) for r in pd.read_csv(a.out).itertuples()}
    new = not os.path.exists(a.out)
    with sync_playwright() as pw, open(a.out, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        plain = pw.chromium.launch(headless=True)
        pctx = plain.new_context(viewport={'width': 1366, 'height': 768}, service_workers='block')
        udir = tempfile.mkdtemp()
        ectx = pw.chromium.launch_persistent_context(
            udir, channel='chromium', headless=True, viewport={'width': 1366, 'height': 768}, service_workers='block',
            args=[f'--disable-extensions-except={EXT}', f'--load-extension={EXT}'])
        if not ectx.service_workers:  # MV3 background worker = the extension is loaded
            try:
                ectx.wait_for_event('serviceworker', timeout=15000)
            except Exception:
                raise SystemExit('extension did not load (no service worker): the "with" condition would be a plain browser')
        i = 0
        for net in nets:
            for k, url in enumerate(urls):
                order = ('with', 'without') if (k + i) % 2 == 0 else ('without', 'with')
                for pos, cond in enumerate(order):
                    if (url, net, cond) in done:
                        continue
                    res = load_once(ectx if cond == 'with' else pctx, url, net)
                    w.writerow(dict(url=url, network=net, condition=cond, order=pos + 1, **res))
                    f.flush()
                    print(f'{net} {url} {cond} (#{pos + 1}) -> {res["status"]} {res["load_ms"]}', flush=True)
            i += 1
        ectx.close()
        plain.close()
    summarize(a.out)


if __name__ == '__main__':
    main()
