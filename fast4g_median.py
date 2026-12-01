"""Fast 4G: predict one load vs predict the typical (median) load of a site.

Run:  python fast4g_median.py [runs.csv]   (default collected/fast4g_repeats/runs.csv, from run_fast4g_repeats.bat)
Needs 2-3 loads per site from the same day. Reports: (1) how much the same page varies between loads, (2) grouped CV over
sites of a model trained on single loads vs one trained on site medians, each scored on single loads and on site medians,
(3) the deployed model on the site medians (these sites are in its training data, so that number is optimistic)."""
import os, sys, warnings
warnings.filterwarnings('ignore'); os.environ['LOKY_MAX_CPU_COUNT'] = '2'
sys.path.insert(0, '.')
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import r2_score
from train_model import to_frame_full, ET_FEATURES, FULL_COLUMNS

RAW = ET_FEATURES[:5]
d = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else 'collected/fast4g_repeats/runs.csv')
d = d[(d.variant == 'baseline') & (d.navigation_status == 'success')]
d = d[(d.request_count > 1) & (d.total_network_bytes > 0) & (d.page_load_time_ms > 100)].reset_index(drop=True)
d['site'] = d.url.str.replace(r'^https?://(www\.)?', '', regex=True).str.rstrip('/').str.lower()
n_load = d.groupby('site').size()
print(f'successful loads {len(d)}, sites {d.site.nunique()}, sites with 3 loads {(n_load >= 3).sum()}, with 2 {(n_load == 2).sum()}')
d = d[d.site.map(n_load) >= 2].reset_index(drop=True)
if d.site.nunique() < 20:
    sys.exit(f'only {d.site.nunique()} sites have 2 or more loads; need at least 20 (finish the collection first)')
print(f'median load {d.page_load_time_ms.median() / 1000:.1f} s (training Fast 4G median 4.5 s)')

# 1. same-day noise
print('\n== 1. Same page, same day, loaded 2-3 times ==')
w = d.sort_values('repeat_number').groupby('site').page_load_time_ms.apply(list)
a, b = np.log1p([v[0] for v in w]), np.log1p([v[1] for v in w])
spread = d.groupby('site').page_load_time_ms.agg(lambda x: x.max() / x.min())
print(f'load 1 predicts load 2: R2 {r2_score(b, a):.3f}; max/min of a site\'s loads: median {spread.median():.2f}x, '
      f'over 2x for {(spread > 2).mean():.0%} of sites')
# how stable is the median? split-half is not possible with 3 loads; report MAD of loads around the site median
dev = np.abs(np.log(d.page_load_time_ms) - np.log(d.site.map(d.groupby('site').page_load_time_ms.median())))
print(f'a single load differs from its site median by a median factor of {np.exp(np.median(dev)):.2f}x')

# site-level table: median features and median load time
S = d.groupby('site').agg(**{c: (c, 'median') for c in RAW}, load_med=('page_load_time_ms', 'median'), url=('url', 'first')).reset_index()
S['network_profile'] = 'Fast_4G'
XS = to_frame_full(S[RAW + ['network_profile']].to_dict('records')).values.astype(float)
d['network_profile'] = 'Fast_4G'
XR = to_frame_full(d[RAW + ['network_profile']].to_dict('records')).values.astype(float)
y_run = np.log1p(d.page_load_time_ms.values)
y_med_s = np.log1p(S.load_med.values)
idx = {s: i for i, s in enumerate(S.site)}
run_site = d.site.map(idx).values

# 2. grouped CV over sites: train on single loads vs on site medians; score both targets
print('\n== 2. Grouped CV over sites (5 folds x 3 seeds), Fast 4G only, v7 inputs ==')
res = {k: [] for k in ['A_single', 'A_median', 'B_single', 'B_median']}
for seed in range(3):
    fold = np.random.default_rng(seed).permutation(len(S)) % 5
    pa_run, pa_site = np.zeros(len(d)), np.zeros(len(S))
    pb_run, pb_site = np.zeros(len(d)), np.zeros(len(S))
    for k in range(5):
        tr_s, te_s = fold != k, fold == k
        tr_r, te_r = tr_s[run_site], te_s[run_site]
        A = ExtraTreesRegressor(300, min_samples_leaf=2, max_features=0.6, random_state=seed, n_jobs=2).fit(XR[tr_r], y_run[tr_r])
        B = ExtraTreesRegressor(300, min_samples_leaf=2, max_features=0.6, random_state=seed, n_jobs=2).fit(XS[tr_s], y_med_s[tr_s])
        pa_run[te_r], pa_site[te_s] = A.predict(XR[te_r]), A.predict(XS[te_s])
        pb_run[te_r], pb_site[te_s] = B.predict(XR[te_r]), B.predict(XS[te_s])
    res['A_single'].append((r2_score(y_run, pa_run), np.abs(np.expm1(pa_run) - d.page_load_time_ms).mean()))
    res['A_median'].append((r2_score(y_med_s, pa_site), np.abs(np.expm1(pa_site) - S.load_med).mean()))
    res['B_single'].append((r2_score(y_run, pb_run), np.abs(np.expm1(pb_run) - d.page_load_time_ms).mean()))
    res['B_median'].append((r2_score(y_med_s, pb_site), np.abs(np.expm1(pb_site) - S.load_med).mean()))
names = {'A_single': 'trained on single loads -> predict one load', 'A_median': 'trained on single loads -> predict site median',
         'B_single': 'trained on medians      -> predict one load', 'B_median': 'trained on medians      -> predict site median'}
for k, v in res.items():
    v = np.array(v)
    print(f'{names[k]}: R2 {v[:, 0].mean():.3f} (+/- {v[:, 0].std():.3f}), mean error {v[:, 1].mean() / 1000:.2f} s')

# 3. the deployed v7 model (trained on older data), applied to this day's medians (these sites were in its training set)
b = joblib.load('model/alo_et.joblib')
Xv = pd.DataFrame(to_frame_full(S[RAW + ['network_profile']].to_dict('records')), columns=FULL_COLUMNS)[b['columns']]
pv = b['model'].predict(Xv)
print(f'\n== 3. Current v7 model on today\'s site medians (seen sites, so optimistic) ==\nR2 {r2_score(y_med_s, pv):.3f}, '
      f'mean error {np.abs(np.expm1(pv) - S.load_med).mean() / 1000:.2f} s, bias x{np.exp(np.mean(pv - y_med_s)):.2f}')
