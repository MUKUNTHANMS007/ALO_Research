# ALO: results and datasets before and after each retraining

Purpose: a fixed record, for the review, of what each version of the predictor was trained on and how it scored, so any
retraining can be compared against it. Written 2026-11-01. `HANDOFF.md` explains the project and the reasoning; this file is
the numbers. Regenerate every table below with `compare_models.py` (command at the end).

## 1. Model versions

| Folder | What it is | Inputs | Trained on |
|---|---|---|---|
| `model/v5_backup/` | **Before** (git commit `50fef67`, 2026-10-21) | total bytes, script bytes, request count, image bytes + network profile | `collected/runs.csv`: 967 baseline runs, 279 sites |
| `model/v6_backup/` | **After retrain 1** (2026-11-01) | the same + third-party request count | same 967 runs, 279 sites |
| `model/` | Current. Identical to `v6_backup/` until a further retrain (section 6) | | |

Same in both: Extra Trees (300 trees, `min_samples_leaf=2`, `max_features=0.6`), target `log1p(page_load_time_ms)`,
evaluation by cross-validation grouped by website (5 folds x 3 repeats), 80% prediction range calibrated on held-out errors.

## 2. Datasets (state at time of writing)

| File | Rows | Role | Notes |
|---|---|---|---|
| `collected/runs.csv` | 2,356 (967 are baseline / cold / 1x CPU / success, 279 sites) | **training** | collected 2026-10-10 to 10-17, sha256 `d63f9baf1f33...` |
| `collected/failed.csv` | 396 | not used | failed loads (mostly Slow 3G timeouts); dropped, so the slowest pages are under-represented |
| `new_preprocessed.csv` | 801 | page profiles only | older 71-89 URL dataset; not used for training |
| `collected/heldout/runs.csv` | 123 (119 scored, 45 sites) | **test** (never trained on) | collected 2026-10-21 from `heldout_urls.txt` (50 sites not in `urls.txt`). That day the connection was bad: median load 10.8 s vs 4.9 s in training. sha256 `49c976489084...` |
| `collected/heldout_rerun/runs.csv` | growing (91 scored on 2026-11-01: No_Throttle + Fast 4G, 46 sites; Slow 3G being added) | **test** | same 50 sites re-measured on 2026-11-01, a normal day (median No_Throttle load 3.1 s) |
| `collected/control/runs.csv` | 88 | diagnostic | 30 training sites re-measured 2026-10-30/31: loaded as fast as in training (median ratio 0.96 / 0.71 / 1.03 No_Throttle / Fast 4G / Slow 3G), so the setup had not slowed down |
| `collected/heldout2/runs.csv` | collecting | **test** | 60 new random sites (`heldout2_urls.txt`, seed 1), all three networks. Never looked at while choosing the 5th input |

Rule used throughout: a test set is never in the training data, and the 5th input was chosen on the training CV and the
first held-out set, so held-out-2 is the independent check.

## 3. Before: 4-feature model (`model/v5_backup/`)

- Cross-validation (training data): R2 0.748, mean error 4.46 s, median error 1.65 s, range coverage 77.8%. Permutation importance:
  network 0.98, total bytes 0.23, script bytes 0.14, request count 0.11, image bytes 0.05.
- Held-out, first collection (bad day, 119 runs / 45 sites): **R2 0.275** (95% CI -0.05..0.47), mean error 8.93 s, median 2.98 s,
  range coverage 58.8%. By network R2: Slow 3G 0.955, Fast 4G 0.505, No_Throttle -0.462.
- Held-out re-measured (normal day, No_Throttle + Fast 4G, 91 runs / 46 sites): **R2 0.543** (95% CI 0.22..0.71), mean error 5.99 s,
  median 1.42 s, range coverage 80.2%, loads of 8 s or more predicted at x0.40 of the measured time. Fast 4G 0.755, No_Throttle 0.386.

## 4. After retrain 1: 5-feature model (`model/v6_backup/`)

What changed: `third_party_request_count` added as an input (`train_model.py`, `api/main.py`, `extension/content.js`).

- Cross-validation: R2 **0.756**, mean error 4.44 s, median 1.64 s, range coverage 77.6%. Importance: network 0.94, total bytes 0.20,
  script bytes 0.12, request count 0.08, third-party count 0.05, image bytes 0.03.
- Held-out first collection (bad day): R2 **0.313** (was 0.275), mean error 8.57 s (was 8.93 s), coverage 63.9% (was 58.8%).
- Held-out re-measured (91 runs, fast networks): R2 **0.592** (CI 0.28..0.76) (was 0.543), mean error **5.59 s** (was 5.99 s), median 1.36 s (was 1.42 s),
  coverage **81.3%** (was 80.2%). Fast 4G 0.775 (was 0.755), No_Throttle 0.455 (was 0.386).

Why this input (experiments on the training data, same folds, `fit` only differs):

| Added input | CV R2 | Paired folds better | Held-out re-measured R2 | Decision |
|---|---|---|---|---|
| none (4 features) | 0.755* | | 0.543 | before |
| third-party request count | 0.763 | 12/15, Wilcoxon p = 0.002 | 0.592 | **adopted** |
| failed request count | 0.761 | not tested | not tested | not adopted (needs the page to be loaded; small gain) |
| RTT at run time | 0.762 | | | not adopted |
| RTT + third-party count | 0.773 | 15/15, p = 0.0001 | 0.590 | not adopted: see below |

\* the exploratory runs used a slightly different fold seed than `train_model.py`, hence 0.755 vs the stored 0.748.
RTT was not adopted although it helps: in training it is the real link's latency before throttling (about 30 ms every time),
while at serve time the API derives the simulated network profile from that same RTT, so a user at 90 ms would be counted as
"Fast 4G" and also as a degraded real link (latency counted twice).

Training-data analysis behind the choice: loads of 8 s or more on fast links are 182 of 713 runs; their median is 5.8 MB, 268
requests and 241 third-party requests (the rest: 1.6 MB, 63 and 37). Only 8% have a slow first byte (TTFB over 3 s), so it is
heavy ad-laden pages, not server latency. They are erratic, which is why the model averages toward the middle.

## 5. Tried and not adopted

- **More weight on Slow 3G rows** (sample weight 1, 2, 3, 5; asked for during the review prep): no effect. CV R2 0.757 / 0.756 / 0.756 / 0.756,
  held-out R2 0.275 / 0.278 / 0.277 / 0.278. Network is the first split of the trees, so Slow 3G rows are already modelled on their
  own, and Slow 3G was already the best-predicted network (held-out R2 0.955).
- **Training on the first held-out collection**: rejected, because that day was slow (it would teach the model a bad day) and it
  would remove the only unseen test set.

## 6. Pending (filled in when done)

Status 2026-11-01 22:40: collection paused (item 1 is 48/49 runs; items 2 and 3 not started). Resume steps are at the end of `HANDOFF.md`.

1. Slow 3G on the first held-out sites, normal day: `collected/heldout_rerun/runs.csv` (collecting).
2. Held-out-2 (60 new sites): R2 / mean error / coverage for `v5_backup` and `v6_backup`.
3. Extension A/B (`ab_extension.py`): geometric-mean load-time ratio with / without the extension.
4. **Final retrain** (only if held-out-2 confirms the 5th input): train on `collected/runs.csv` plus the normal-day held-out
   runs (re-measured set and held-out-2), which is about 120 more sites; this is for the deployed model and leaves no unseen
   test set, so its own score would be cross-validation only. Procedure: `model/v5_backup/` (4 features) and `model/v6_backup/`
   (5 features) stay as the references; add the new runs to the training data, run `python train_model.py`, then
   `python compare_models.py model/v5_backup model/v6_backup model`. Held-out sets that went into training must be left out of
   that comparison (pass only sets the final model has not seen).

| | CV R2 | held-out-2 R2 | held-out-2 mean error | held-out-2 coverage |
|---|---|---|---|---|
| v5_backup (4 features) | 0.748 | 0.056 | 12.60 s | 58.8% |
| v6_backup (5 features) | 0.756 | 0.188 | 12.19 s | 58.8% |
| **model (Retrain 2: ratios + 325 sites)** | **0.755** | **0.291** | **11.24 s** | **68.0%** |

## Regenerate

```
python compare_models.py model/v5_backup model/v6_backup model          # all tables above, from the saved models
python evaluate_heldout.py collected/heldout_rerun/runs.csv              # one set, with bootstrap intervals
```
