"""Score the exported predictor on websites it never saw: collected/heldout/runs.csv (collect.py on heldout_urls.txt).

Run:  python evaluate_heldout.py [path/to/runs.csv]
The model gets what the extension would send (the page's measured bytes and request count + the network profile), exactly as in
cross-validation, so the numbers are comparable with model/alo_et.joblib's metrics. Reported with bootstrap intervals over
websites (a site's three network runs are not independent), per network, and against two reference points: guessing the
training median per network, and the single-tree rule view. Also scores the range the API shows (target coverage 80%) and what
happens when the API does NOT get page bytes (unseen URL -> median page)."""
import json
import sys
import warnings

import joblib
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.metrics import r2_score

from train_model import FEATURES, PROFILES, apply_band, to_frame, to_frame_full

warnings.filterwarnings('ignore')
PATH = sys.argv[1] if len(sys.argv) > 1 else 'collected/heldout/runs.csv'
RNG = np.random.default_rng(0)


def load():
    d = pd.read_csv(PATH)
    d = d[(d.variant == 'baseline') & (d.cpu_profile == 'cpu_1x') & (d.cache_state == 'cold') & (d.navigation_status == 'success')]
    d = d[(d.request_count > 1) & (d.total_network_bytes > 0) & (d.page_load_time_ms > 100)].reset_index(drop=True)
    d['site'] = d.url.str.replace(r'^https?://(www\.)?', '', regex=True).str.rstrip('/').str.lower()
    return d


def metrics(actual_ms, pred_ms, lo_ms=None, hi_ms=None):
    la, lp = np.log1p(actual_ms), np.log1p(pred_ms)
    ratio = pred_ms / actual_ms
    out = {'n': len(actual_ms), 'R2_log': r2_score(la, lp), 'MAE_s': np.abs(pred_ms - actual_ms).mean() / 1000,
           'medAE_s': np.median(np.abs(pred_ms - actual_ms)) / 1000, 'within_2x_%': 100 * ((ratio >= .5) & (ratio <= 2)).mean(),
           'spearman': spearmanr(pred_ms, actual_ms)[0]}
    if lo_ms is not None:
        out['range_coverage_%'] = 100 * ((actual_ms >= lo_ms) & (actual_ms <= hi_ms)).mean()
    return out


def boot_ci(d, fn, n=1000):
    """95% bootstrap interval for fn(frame) by resampling whole websites."""
    sites = d.site.unique()
    groups = {s: d[d.site == s] for s in sites}
    vals = []
    for _ in range(n):
        pick = RNG.choice(sites, len(sites))
        vals.append(fn(pd.concat([groups[s] for s in pick])))
    return np.percentile(vals, [2.5, 97.5])


def main():
    d = load()
    et, tree = joblib.load('model/alo_et.joblib'), joblib.load('model/alo_tree.joblib')
    table = et['metrics']['interval']['table']
    rows = d[FEATURES + ['network_profile']].to_dict('records')
    d['pred_ms'] = np.expm1(et['model'].predict(to_frame_full(rows)))
    d['tree_ms'] = np.expm1(tree['model'].predict(to_frame(rows)))
    bands = [apply_band(table, p, n) for p, n in zip(d.pred_ms, d.network_profile)]
    d['lo_ms'], d['hi_ms'] = [b[0] for b in bands], [b[1] for b in bands]

    # references: training median per network; API fallback for an unseen URL (median page, no browser bytes)
    train = pd.read_csv('collected/runs.csv')
    train = train[(train.variant == 'baseline') & (train.cpu_profile == 'cpu_1x') & (train.cache_state == 'cold') & (train.navigation_status == 'success')]
    train = train[(train.request_count > 1) & (train.total_network_bytes > 0) & (train.page_load_time_ms > 100)]
    med = train.groupby('network_profile').page_load_time_ms.median()
    d['median_ms'] = d.network_profile.map(med)
    glob = json.load(open('model/url_profiles.json'))['_global']
    fallback = [{**glob, 'network_profile': n} for n in d.network_profile]
    d['fallback_ms'] = np.expm1(et['model'].predict(to_frame_full(fallback)))

    print(f'held-out file: {PATH}\nruns scored {len(d)}  sites {d.site.nunique()}  networks {d.network_profile.value_counts().to_dict()}')
    print(f'page size (MB) median: held-out {d.total_network_bytes.median() / 1e6:.2f} vs training {train.total_network_bytes.median() / 1e6:.2f} | '
          f'load time (s) median: held-out {d.page_load_time_ms.median() / 1000:.1f} vs training {train.page_load_time_ms.median() / 1000:.1f}')
    cv = et['metrics']
    print(f"expected from cross-validation: R2 {cv['r2_log']:.3f}  MAE {cv['mae_ms'] / 1000:.2f} s  median AE {cv['median_ae_ms'] / 1000:.2f} s  range coverage "
          f"{100 * cv['interval']['coverage_crossfit']['overall']:.1f}%\n")

    a = d.page_load_time_ms.values
    res = {'Extra Trees (predictor)': metrics(a, d.pred_ms.values, d.lo_ms.values, d.hi_ms.values),
           'single tree (rule view)': metrics(a, d.tree_ms.values),
           'median per network (no model)': metrics(a, d.median_ms.values),
           'API fallback: median page, no bytes': metrics(a, d.fallback_ms.values)}
    print(pd.DataFrame(res).T.round(3).to_string())

    if d.site.nunique() >= 8:
        print('\n95% bootstrap intervals over websites (Extra Trees):')
        for name, fn in (('R2_log', lambda x: r2_score(np.log1p(x.page_load_time_ms), np.log1p(x.pred_ms))),
                         ('MAE_s', lambda x: np.abs(x.pred_ms - x.page_load_time_ms).mean() / 1000),
                         ('range_coverage_%', lambda x: 100 * ((x.page_load_time_ms >= x.lo_ms) & (x.page_load_time_ms <= x.hi_ms)).mean())):
            lo, hi = boot_ci(d, fn)
            print(f'  {name:18s} {fn(d):7.3f}   [{lo:.3f}, {hi:.3f}]')

    print('\nper network (Extra Trees):')
    per = {}
    for n in PROFILES:
        x = d[d.network_profile == n]
        if len(x) >= 5:
            per[n] = metrics(x.page_load_time_ms.values, x.pred_ms.values, x.lo_ms.values, x.hi_ms.values)
    print(pd.DataFrame(per).T.round(3).to_string())
    bias = np.exp((np.log1p(d.pred_ms) - np.log1p(a)).mean())
    print(f'\nbias: predictions are on average x{bias:.2f} of the measured time (geometric); by speed of the real load:')
    cls = pd.cut(a, [0, 3000, 8000, 1e9], labels=['<3 s', '3-8 s', '>=8 s'])
    print(d.assign(cls=cls).groupby('cls').apply(lambda x: pd.Series({'n': len(x), 'bias_x': np.exp((np.log1p(x.pred_ms) - np.log1p(x.page_load_time_ms)).mean()),
          'coverage_%': 100 * ((x.page_load_time_ms >= x.lo_ms) & (x.page_load_time_ms <= x.hi_ms)).mean()})).round(2).to_string())
    print('\n5 largest misses:')
    d['abs_err_s'] = np.abs(d.pred_ms - a) / 1000
    print(d.nlargest(5, 'abs_err_s')[['site', 'network_profile', 'total_network_bytes', 'page_load_time_ms', 'pred_ms', 'lo_ms', 'hi_ms']].round(0).to_string(index=False))


if __name__ == '__main__':
    main()
