"""Pre-collection check: is today a normal day, and can this laptop run a long collection?

Run:  python check_connection.py [--sites 8]
Exit code 0 = OK to collect, 1 = do not collect now (the reason is printed).

Why: two of three held-out collection days (2026-10-21, 2026-11-04) were 3-4x slower than training, which ruined those test
sets, and the 2026-11-28 Fast 4G collection froze when the laptop ran out of memory and went to sleep on battery.
Checks:
  1. connection: load a few training sites unthrottled and compare with their median training load time
     (median ratio must be below 1.5);
  2. free memory: at least 3 GB (Chromium plus the collector need about 1-2 GB);
  3. power: plugged in (a 2-3 h collection on battery risks sleep)."""
import argparse
import sys
import time

import numpy as np
import pandas as pd
import psutil
from playwright.sync_api import sync_playwright

MAX_RATIO, MIN_FREE_GB = 1.5, 3.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sites', type=int, default=8)
    a = ap.parse_args()
    problems = []

    free_gb = psutil.virtual_memory().available / 1024 ** 3
    print(f'Free memory: {free_gb:.1f} GB (need {MIN_FREE_GB:.0f} GB)')
    if free_gb < MIN_FREE_GB:
        top = sorted(psutil.process_iter(['name', 'memory_info']), key=lambda p: -(p.info['memory_info'].rss if p.info['memory_info'] else 0))[:5]
        print('  biggest programs: ' + ', '.join(f"{p.info['name']} {p.info['memory_info'].rss / 1024 ** 3:.1f} GB" for p in top))
        problems.append('not enough free memory: close heavy programs (for WSL run "wsl --shutdown")')

    bat = psutil.sensors_battery()
    if bat is not None:
        print(f'Power: {"plugged in" if bat.power_plugged else "ON BATTERY"} ({bat.percent:.0f}%)')
        if not bat.power_plugged:
            problems.append('laptop is on battery: plug it in')

    d = pd.read_csv('collected/runs.csv')
    d = d[(d.variant == 'baseline') & (d.cpu_profile == 'cpu_1x') & (d.cache_state == 'cold') &
          (d.navigation_status == 'success') & (d.network_profile == 'No_Throttle')]
    med = d.groupby('url').page_load_time_ms.median()
    med = med[(med > 800) & (med < 6000)]
    urls = list(med.sample(a.sites, random_state=int(time.time()) % 10000).index)
    ratios = []
    print(f'\nConnection: loading {len(urls)} training sites unthrottled')
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        for u in urls:
            ctx = b.new_context(service_workers='block')
            try:
                p = ctx.new_page()
                p.goto(u, wait_until='load', timeout=60000)
                t = p.evaluate("performance.getEntriesByType('navigation')[0].loadEventEnd")
                ratios.append(t / med[u])
                print(f'  {u:45s} now {t / 1000:5.1f} s   training {med[u] / 1000:5.1f} s   ratio {t / med[u]:.2f}', flush=True)
            except Exception as e:
                print(f'  {u:45s} FAILED ({str(e).splitlines()[0][:60]})')
            finally:
                ctx.close()
        b.close()
    if len(ratios) < len(urls) // 2:
        problems.append('most test loads failed: check the internet connection')
    elif ratios:
        r = float(np.median(ratios))
        print(f'Median ratio now / training: {r:.2f} (must be below {MAX_RATIO})')
        if r >= MAX_RATIO:
            problems.append(f'connection is slow today (pages load {r:.1f}x slower than in training): collect another day')

    if problems:
        print('\nDO NOT COLLECT NOW:\n' + '\n'.join(f'  - {p}' for p in problems))
        sys.exit(1)
    print('\nOK to collect.')


if __name__ == '__main__':
    main()
