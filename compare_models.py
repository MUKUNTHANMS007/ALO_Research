"""Score two or more saved model folders on the same data, as markdown tables (for RETRAIN_COMPARISON.md).

Run:  python compare_models.py model/v5_backup model [--sets name=path ...]
Each folder needs alo_et.joblib. A model's own `columns` list says which inputs it uses, so a 4-feature and a 5-feature
model can be scored side by side. Evaluation sets default to the held-out collections that exist; every set is
baseline / cold cache / 1x CPU / successful loads only (the same filter as evaluate_heldout.py). None of the sets may be
in a model's training data, or its row is marked 'seen' by the caller, not by this script."""
import argparse
import os
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import r2_score

from train_model import PROFILES, apply_band

warnings.filterwarnings('ignore')
SETS = {'heldout-1 (2026-10-21, bad connection day)': 'collected/heldout/runs.csv',
        'heldout-1 re-measured (2026-11-01, No_Throttle+Fast_4G; Slow_3G if present)': 'collected/heldout_rerun/runs.csv',
        'heldout-2 (60 new sites)': 'collected/heldout2/runs.csv'}


def load(path):
    d = pd.read_csv(path)
    d = d[(d.variant == 'baseline') & (d.cpu_profile == 'cpu_1x') & (d.cache_state == 'cold') & (d.navigation_status == 'success')]
    d = d[(d.request_count > 1) & (d.total_network_bytes > 0) & (d.page_load_time_ms > 100)].reset_index(drop=True)
    d['site'] = d.url.str.replace(r'^https?://(www\.)?', '', regex=True).str.rstrip('/').str.lower()
    req = np.maximum(1, d.get('request_count', 1))
    tot = np.maximum(1, d.get('total_network_bytes', 1))
    tp = d.get('third_party_request_count', 0)
    sc = d.get('script_bytes', 0)
    im = d.get('image_bytes', 0)
    d['tracker_ratio'] = tp / req
    d['script_share'] = sc / tot
    d['image_share'] = im / tot
    d['log_bytes_per_req'] = np.log1p(tot / req)
    return d


def predict(bundle, d):
    X = pd.DataFrame({c: (d.network_profile == c.removeprefix('network_profile_')).astype(int)
                      if c.startswith('network_profile_') else d[c] for c in bundle['columns']})
    return np.expm1(bundle['model'].predict(X))


def score(d, bundle):
    pred = predict(bundle, d)
    table = bundle['metrics']['interval']['table']
    bands = np.array([apply_band(table, p, n) for p, n in zip(pred, d.network_profile)])
    act = d.page_load_time_ms.values
    cover = (act >= bands[:, 0]) & (act <= bands[:, 1])
    big = act >= 8000
    out = {'runs': len(d), 'sites': d.site.nunique(), 'R2 (log)': r2_score(np.log1p(act), np.log1p(pred)),
           'mean error (s)': np.abs(pred - act).mean() / 1000, 'median error (s)': np.median(np.abs(pred - act)) / 1000,
           'within 2x (%)': 100 * ((pred / act >= .5) & (pred / act <= 2)).mean(),
           '80% range coverage (%)': 100 * cover.mean(),
           'bias on loads >= 8 s (x)': float(np.exp((np.log1p(pred[big]) - np.log1p(act[big])).mean())) if big.any() else np.nan}
    per = {}
    for n in PROFILES:
        m = (d.network_profile == n).values
        if m.sum() >= 5:
            per[n] = (r2_score(np.log1p(act[m]), np.log1p(pred[m])), np.abs(pred[m] - act[m]).mean() / 1000, int(m.sum()))
    return out, per


def md(df):
    cols = list(df.columns)
    lines = ['| ' + ' | '.join([''] + cols) + ' |', '|' + '---|' * (len(cols) + 1)]
    for i, r in df.iterrows():
        lines.append('| ' + ' | '.join([str(i)] + [f'{v:.3f}' if isinstance(v, float) else str(v) for v in r]) + ' |')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('models', nargs='+')
    ap.add_argument('--sets', nargs='*', default=[], help='extra name=path evaluation sets')
    a = ap.parse_args()
    sets = {**SETS, **dict(s.split('=', 1) for s in a.sets)}
    bundles = {m: joblib.load(os.path.join(m, 'alo_et.joblib')) for m in a.models}
    print('## Cross-validation figures stored with each model (training data only)\n')
    cv = {m: {'inputs': ', '.join(b['metrics']['inputs']), 'runs': b['metrics']['runs'], 'sites': b['metrics']['urls'],
              'CV R2 (log)': b['metrics']['r2_log'], 'CV mean error (s)': b['metrics']['mae_ms'] / 1000,
              'CV median error (s)': b['metrics']['median_ae_ms'] / 1000,
              'range coverage, cross-fitted (%)': 100 * b['metrics']['interval']['coverage_crossfit']['overall']}
          for m, b in bundles.items()}
    print(md(pd.DataFrame(cv).T), '\n')
    for name, path in sets.items():
        if not os.path.exists(path):
            continue
        d = load(path)
        print(f'## {name}\n\n`{path}`\n')
        rows, pernet = {}, {}
        for m, b in bundles.items():
            rows[m], pernet[m] = score(d, b)
        print(md(pd.DataFrame(rows).T), '\n')
        net = {m: {f'{n} R2 / mean err (s) / n': f'{v[0]:.3f} / {v[1]:.2f} / {v[2]}' for n, v in p.items()} for m, p in pernet.items()}
        print(md(pd.DataFrame(net).T), '\n')


if __name__ == '__main__':
    main()
