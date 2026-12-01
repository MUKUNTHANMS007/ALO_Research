"""Test of the "day speed factor": correct a frozen model's predictions by how fast pages load today.

Run:  python evaluate_day_factor.py [--model model/v6_backup] [--k 5] [--draws 200]

Idea: load time depends on the day's connection, which page features cannot see (slow days: the model under-predicts; fast
days: it over-predicts). At prediction time, load K reference websites, measure  factor = median(actual / predicted)  over them,
and multiply every other prediction that day by the factor. No retraining: the model is frozen, the factor is one number per day.

Test (no fitting on the scored sites): within each recorded day and network, draw K reference sites at random, estimate the
factor on them only, apply it to the *other* sites, score those, compare with the uncorrected predictions on the same rows.
Repeated over many random draws. K = 5 is the pre-set rule; other K are a sensitivity check only.
Variants: 'same network' (reference loads on the same network as the scored ones) and 'unthrottled reference' (reference
loads on No_Throttle applied to every network, which is what a live tool would measure).
Default model v6 (trained on collected/runs.csv only), so every held-out set is unseen by it.

FROZEN RULE (fixed 2026-12-01, after the first run on the three days below; do not change it after looking at new data):
  K = 5 reference sites, loaded on the same network the prediction is for (a live tool measures the user's real network);
  factor f = median(actual / predicted) over them;
  if f < 0.67 or f > 1.5 (the day is clearly unusual): multiply every prediction (and its range) by f; otherwise leave it.
The three days below were used to design this rule, so its scores on them are a check, not a test. The test is a new day:
  python evaluate_day_factor.py --day "2026-12-xx=collected/heldout3/runs.csv"
using sites that no model was trained on and that were not used to design the rule."""
import argparse
import os
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import r2_score

from compare_models import load, predict

warnings.filterwarnings('ignore')
K_RULE, LOW, HIGH = 5, 0.67, 1.5  # the frozen rule (see docstring)


def day_factor(actual_ms, predicted_ms):
    """Day speed factor from the reference loads, and whether the frozen rule applies it."""
    f = float(np.exp(np.median(np.log(actual_ms) - np.log(predicted_ms))))
    return f, (f < LOW or f > HIGH)


DAYS = {'2026-10-21 (slow day)': 'collected/heldout/runs.csv',
        '2026-11-01 (normal day)': 'collected/heldout_rerun/runs.csv',
        '2026-11-04 (slow day)': 'collected/heldout2/runs.csv'}


def metrics(act, pred):
    la, lp = np.log1p(act), np.log1p(pred)
    return dict(r2=r2_score(la, lp), mae=np.abs(pred - act).mean() / 1000, bias=float(np.exp(np.mean(np.log(pred) - np.log(act)))),
                in2x=100 * np.mean((pred / act >= .5) & (pred / act <= 2)))


def run_day(d, bundle, k, draws, rng, unthrottled_ref):
    d = d.copy()
    d['pred'] = predict(bundle, d)
    d['logr'] = np.log(d.page_load_time_ms) - np.log(d.pred)
    out = []
    nets = sorted(d.network_profile.unique())
    for net in nets:
        test_rows = d[d.network_profile == net]
        ref_pool = d[d.network_profile == ('No_Throttle' if unthrottled_ref else net)]
        sites = np.intersect1d(test_rows.site.unique(), ref_pool.site.unique()) if unthrottled_ref else test_rows.site.unique()
        if len(test_rows.site.unique()) < k + 10 or len(sites) < k:
            continue
        for _ in range(draws):
            ref = rng.choice(sites, k, replace=False)
            r = ref_pool[ref_pool.site.isin(ref)]
            factor, applied = day_factor(r.page_load_time_ms.values, r.pred.values)
            t = test_rows[~test_rows.site.isin(ref)]
            act, pred = t.page_load_time_ms.values, t.pred.values
            base, corr = metrics(act, pred), metrics(act, pred * factor)
            rule = corr if applied else base
            out.append(dict(network=net, factor=factor, applied=applied, **{f'{m}_before': v for m, v in base.items()},
                            **{f'{m}_after': v for m, v in corr.items()}, **{f'{m}_rule': v for m, v in rule.items()}))
    return pd.DataFrame(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='model/v6_backup')
    ap.add_argument('--k', type=int, default=5)
    ap.add_argument('--draws', type=int, default=200)
    ap.add_argument('--sensitivity', default='3,8', help='other K values to report (summary only)')
    ap.add_argument('--day', action='append', default=[], help='name=path of a new day to test; replaces the default days')
    a = ap.parse_args()
    if a.day:
        DAYS.clear()
        DAYS.update(dict(x.split('=', 1) for x in a.day))
    bundle = joblib.load(os.path.join(a.model, 'alo_et.joblib'))
    print(f'Model {a.model} (frozen; inputs: {", ".join(bundle["metrics"]["inputs"])})\n')
    print(f'### Frozen rule: K = {K_RULE}, same network, correct only if the day factor is below {LOW} or above {HIGH}\n')
    print('| Day | Network | Sites | Rule applied in | R2: none / always / **rule** | Mean error: none / always / rule | '
          'Within 2x: none / always / rule |')
    print('|---|---|---|---|---|---|---|')
    for day, path in DAYS.items():
        if not os.path.exists(path):
            continue
        d = load(path)
        r = run_day(d, bundle, K_RULE, a.draws, np.random.default_rng(0), False)
        for net, g in r.groupby('network'):
            print(f'| {day} | {net} | {d[d.network_profile == net].site.nunique()} | {g.applied.mean():.0%} of draws | '
                  f'{g.r2_before.mean():.3f} / {g.r2_after.mean():.3f} / **{g.r2_rule.mean():.3f}** | '
                  f'{g.mae_before.mean():.2f} / {g.mae_after.mean():.2f} / {g.mae_rule.mean():.2f} s | '
                  f'{g.in2x_before.mean():.0f}% / {g.in2x_after.mean():.0f}% / {g.in2x_rule.mean():.0f}% |')
    print()
    for unthrottled in (False, True):
        print(f'### Reference loads on {"No_Throttle, applied to every network (as a live tool would)" if unthrottled else "the same network"}'
              f', K = {a.k}, {a.draws} random draws per day and network\n')
        print('| Day | Network | Sites | Day factor (median, 10-90%) | R2 before -> after | Mean error before -> after | '
              'Bias before -> after | Within 2x before -> after |')
        print('|---|---|---|---|---|---|---|---|')
        for day, path in DAYS.items():
            if not os.path.exists(path):
                continue
            d = load(path)
            r = run_day(d, bundle, a.k, a.draws, np.random.default_rng(0), unthrottled)
            if r.empty:
                continue
            for net, g in r.groupby('network'):
                n_sites = d[d.network_profile == net].site.nunique()
                f = g.factor
                print(f'| {day} | {net} | {n_sites} | x{f.median():.2f} ({f.quantile(.1):.2f}-{f.quantile(.9):.2f}) | '
                      f'{g.r2_before.mean():.3f} -> **{g.r2_after.mean():.3f}** | {g.mae_before.mean():.2f} -> {g.mae_after.mean():.2f} s | '
                      f'x{g.bias_before.mean():.2f} -> x{g.bias_after.mean():.2f} | {g.in2x_before.mean():.0f}% -> {g.in2x_after.mean():.0f}% |')
            better = (r.r2_after > r.r2_before).mean()
            print(f'| {day} | all | | | R2 improved in {better:.0%} of draws | | | |')
        print()
    print('### Sensitivity: mean R2 gain (after - before) for other K, same-network reference\n')
    for k in [int(x) for x in a.sensitivity.split(',') if x] + [a.k]:
        gains = []
        for day, path in DAYS.items():
            if os.path.exists(path):
                r = run_day(load(path), bundle, k, a.draws, np.random.default_rng(1), False)
                gains.append(f'{day.split(" ")[0]} {(r.r2_after - r.r2_before).mean():+.3f}')
        print(f'K = {k}: ' + ', '.join(gains))


if __name__ == '__main__':
    main()
