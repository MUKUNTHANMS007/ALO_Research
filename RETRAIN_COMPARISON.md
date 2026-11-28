# ALO: results and datasets before and after each retraining

Purpose: a fixed record, for the review, of what each version of the predictor was trained on and how it scored, so any
retraining can be compared against it. Written 2026-11-01, updated 2026-11-28 (retrain 2 = v7, held-out-2 results, leakage
note; see section 7). `HANDOFF.md` explains the project and the reasoning; this file is the numbers. Regenerate every table
below with `compare_models.py` (command at the end).

## 1. Model versions

| Folder | What it is | Inputs | Trained on |
|---|---|---|---|
| `model/v5_backup/` | **Before** (git commit `50fef67`, 2026-10-21) | total bytes, script bytes, request count, image bytes + network profile | `collected/runs.csv`: 967 baseline runs, 279 sites |
| `model/v6_backup/` | **After retrain 1** (2026-11-01) | the same + third-party request count | same 967 runs, 279 sites |
| `model/v7_backup/` | **Misleading name:** a copy of `v6_backup/` taken *before* retrain 2 (the files are byte-identical). It is not the v7 model. | | |
| `model/` | **Current = v7, retrain 2** (git commit `de06083`, 2026-11-11). Exists only here; there is no separate backup folder of it yet | the 5 above + 4 ratios: third-party share of requests, script share of bytes, image share of bytes, log(bytes per request) | 1,090 runs, 325 sites: the 967 training runs **plus the 123 re-measured held-out-1 runs (46 sites)** |

Same in both: Extra Trees (300 trees, `min_samples_leaf=2`, `max_features=0.6`), target `log1p(page_load_time_ms)`,
evaluation by cross-validation grouped by website (5 folds x 3 repeats), 80% prediction range calibrated on held-out errors.

## 2. Datasets (state at time of writing)

| File | Rows | Role | Notes |
|---|---|---|---|
| `collected/runs.csv` | 2,356 (967 are baseline / cold / 1x CPU / success, 279 sites) | **training** | collected 2026-10-10 to 10-17, sha256 `d63f9baf1f33...` |
| `collected/failed.csv` | 396 | not used | failed loads (mostly Slow 3G timeouts); dropped, so the slowest pages are under-represented |
| `new_preprocessed.csv` | 801 | page profiles only | older 71-89 URL dataset; not used for training |
| `collected/heldout/runs.csv` | 123 (119 scored, 45 sites) | **test** (never trained on) | collected 2026-10-21 from `heldout_urls.txt` (50 sites not in `urls.txt`). That day the connection was bad: median load 10.8 s vs 4.9 s in training. sha256 `49c976489084...` |
| `collected/heldout_rerun/runs.csv` | 126 (123 scored, 46 sites; Slow 3G finished: 33 rows) | test for v5/v6, **training data for v7** | same 50 sites re-measured on 2026-11-01, a normal day (median No_Throttle load 3.1 s) |
| `collected/control/runs.csv` | 88 | diagnostic | 30 training sites re-measured 2026-10-30/31: loaded as fast as in training (median ratio 0.96 / 0.71 / 1.03 No_Throttle / Fast 4G / Slow 3G), so the setup had not slowed down |
| `collected/heldout2/runs.csv` | 109 (97 scored, 48 of 60 sites), plus 21 failures | **test** (the only set no model has trained on) | 60 new random sites (`heldout2_urls.txt`, seed 1), collected 2026-11-04. Only No_Throttle and Fast 4G are usable: Slow 3G stopped after 3 successes / 7 failures. **Slow-connection day** (section 7) |

Rule used throughout: a test set is never in the training data, and the 5th input was chosen on the training CV and the
first held-out set, so held-out-2 is the independent check. v7 broke the first half of this rule for held-out-1 on purpose
(its sites were moved into training); see section 7.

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

## 6. Status of the items planned on 2026-11-01

1. Slow 3G on the first held-out sites, normal day: **done** (2026-11-01, 33 rows in `collected/heldout_rerun/runs.csv`).
   v5 / v6 on the full re-measured set (123 runs, all three networks): R2 0.692 / 0.724, coverage 79.7% / 79.7%, Slow 3G R2 0.923 / 0.928.
2. Held-out-2 (60 new sites): **done, but on a slow-connection day** (section 7). Usable for No_Throttle and Fast 4G only.
3. Extension A/B (`ab_extension.py`): **done 2026-11-28, 08:30-08:59**, on a normal day (connection check: 8 training sites loaded at
   a median 1.01x their training time). Output `collected/ab_extension_2026-11-28.csv`; the old `collected/ab_extension.csv` (one load
   from an earlier day) is not used. 24 training sites, 96 loads, 1 failure (Fast 4G, without extension), 47 complete pairs.
   **Result: no measurable speed-up.**

   | Network | Pairs | Load time with / without (geometric mean) | 95% CI (bootstrap over sites) | Faster with extension |
   |---|---|---|---|---|
   | Slow 3G | 24 | 0.983 (1.7% faster) | 0.913 - 1.035 | 42% of sites |
   | Fast 4G | 23 | 1.083 (8% slower) | 0.970 - 1.231 | 39% of sites |
   | All | 47 | 1.031 | 0.955 - 1.110 | 40% of sites |

   Both intervals include 1.0 (no effect). On Slow 3G, 16 of 24 sites changed by 2% or less. Bytes transferred fell only 3% (geometric
   mean), requests were unchanged, so the extension removes very little from these pages: Chrome's preload scanner fetches images and
   scripts from the raw HTML before the content script can mark them lazy, and many sites already lazy-load. One clear gain
   (adidas.com: 0.48 on Slow 3G, 0.65 on Fast 4G); the largest losses are on Fast 4G (pypi.org 3.17, wayfair.com 1.74, ikea.com 1.47).
   The run-order effect was present (Fast 4G: 1.145 when the extension ran first, 1.02 when it ran second) and is balanced by the
   alternating design. The measure is the `load` event, not LCP or visual completeness.
4. Final retrain: **done differently from the plan** (section 7). The plan was to add both normal-day held-out sets; v7 added only
   the re-measured held-out-1 runs (held-out-2 was a slow day) and also added 4 ratio inputs, which the plan did not include.

## 7. Retrain 2 (v7, 2026-11-11) and what its numbers mean

What changed: 4 ratio inputs added (`RATIO_FEATURES` in `train_model.py`, computed in `to_frame_full`, so the API computes them
too), and `collected/heldout_rerun/runs.csv` appended to the training data (+123 runs, +46 sites). Same Extra Trees settings.

Scores (re-run with `compare_models.py` on 2026-11-28):

| | CV R2 | CV mean error | held-out-2 R2 | held-out-2 mean error | held-out-2 median error | held-out-2 coverage |
|---|---|---|---|---|---|---|
| v5_backup (4 features) | 0.748 | 4.46 s | 0.056 | 12.60 s | 5.08 s | 58.8% |
| v6_backup (5 features) | 0.756 | 4.44 s | 0.188 | 12.19 s | 5.27 s | 58.8% |
| **model = v7 (9 features, 325 sites)** | **0.755** | **4.35 s** | **0.291** | **11.24 s** | **5.40 s** | **68.0%** |

Held-out-2 by network (R2): v5 Fast 4G 0.525 / No_Throttle -0.433; v6 0.590 / -0.232; v7 0.607 / -0.038.

How to read this:

1. **Only held-out-2 is a valid test of v7.** v7 was trained on the re-measured held-out-1 runs, and held-out-1 (2026-10-21) is the
   same 46 sites. Its scores there (R2 0.943 on the re-measured set, 0.420 on the 2026-10-21 set) are **leaked; do not report them.**
2. **Held-out-2 was collected on a slow-connection day** (2026-11-04). Median load: No_Throttle 11.4 s vs 2.6 s in training, Fast 4G
   12.4 s vs 4.5 s, with pages only somewhat heavier (median ~4.1 MB vs ~3 MB). The same pattern as 2026-10-21. So its low R2 says
   mostly that the model cannot see the day's connection quality, not only that it generalizes badly. There was no same-day control
   run, so the two cannot be fully separated.
3. **v7 is not better than v6 in cross-validation** (0.755 vs 0.756). Its held-out-2 gain (0.188 -> 0.291) comes with wide uncertainty
   (48 sites, one slow day). The held-out-2 data was committed together with the ratio features (`de06083`), so held-out-2 may have been
   seen when they were chosen; if so it is not a fully independent test of them.
4. Honest summary of accuracy on unseen sites: R2 about 0.55-0.6 on a normal-connection day (v6 on the re-measured held-out-1, before
   it was used for training), about 0.2-0.3 on a slow day. Cross-validation (0.755) is optimistic.

Next step for a clean number: collect a fresh held-out set (new sites, never used for any choice) on a day that passes the connection
check, and score v6 and v7 on it. Before any further retrain, copy `model/` to a correctly named folder (e.g. `model/v7/`).

## Regenerate

```
python compare_models.py model/v5_backup model/v6_backup model          # all tables above, from the saved models
python evaluate_heldout.py collected/heldout2/runs.csv                   # one set, with bootstrap intervals
python ab_extension.py --summarize --out collected/ab_extension_2026-11-28.csv   # extension A/B result
```

`compare_models.py` prints held-out-1 tables for `model` too; for v7 those are leaked (section 7, point 1). It does not know which
sets a model was trained on.
