# ALO (Adaptive Latency Optimization): project handoff

Self-contained summary for someone (or an LLM session) with no prior context. `README.md` has the full operating
notes and `ALO_Training_Report.md` the detailed results; read this file first, then those.
Written 2026-10-15, updated 2026-11-28 (v7 model, held-out-2 result, leakage note, extension A/B started; **read section 10 first for the current state**), 2026-11-01 (held-out test, 5-feature retrain, extension A/B; see sections 4 and 9; before/after numbers in `RETRAIN_COMPARISON.md`), earlier 2026-10-21 (4-feature predictor, prediction ranges, permutation importance; earlier update 2026-10-17: back-to-back collection finished, models retrained).

## 1. What the project is for

ALO predicts how long a web page will take to load, given its size and the network it is loaded on, and estimates how much
load-reduction methods would save (lazy-load images, defer third-party scripts, compress media, limit fonts). A Chrome
extension applies some of them live and reports the measured load time back to the API; a dashboard shows predictions next
to measurements. An optional Windows tray agent samples system-wide network conditions (RTT, throughput, per-app
connection times) for an "OS Agent" dashboard page.

It is a working prototype by one person on one Windows machine (Python 3.12, git repo, branch `main`).

## 2. Repo map

| Part | Files |
|---|---|
| Data collector | `collect.py`, `urls.txt` (324 URLs). Playwright + headless Chromium. CDP throttling gives 3 networks: `No_Throttle`, `Fast_4G` (40 ms, 9 Mbit/s), `Slow_3G` (400 ms, 400 kbit/s). Records load time (`loadEventEnd`), bytes per resource type, CPU. "Variants" block a resource type (`no_images`, `no_fonts`, `no_media`, `no_third_party_scripts`) to measure its effect. |
| Training | `train_new.py` (evaluation only), `train_model.py` (exports models), `train_savings.py` (calibrates savings). Legacy: `train_all.py`, `train_v2.py`, `train_tree.py`, `clean.py`. |
| API + dashboard | `api/main.py` (FastAPI: `python -m uvicorn api.main:app --port 8000`), `ui/` (static dashboard served at `/`) |
| Browser extension | `extension/` (Chrome MV3: `content.js`, `background.js`, `defer_main.js`, `popup.*`) |
| OS agent | `agent/telemetry.py`, `agent/tray.py`, `agent/alo_agent.pyw`, `demo.py` |
| Models | `model/alo_et.joblib` (Extra Trees **predictor**, v7 since 2026-11-11: 9 page inputs + network, trained on 1,090 runs / 325 sites; 5 inputs from 2026-11-01, 4 before; also holds the prediction-range table and permutation importance). **`model/v7_backup/` is a copy of v6, not v7**; v7 exists only in `model/`, `model/alo_tree.joblib` (single tree, rule view only), `model/url_profiles.json` (page composition for 279 URLs), `model/savings_calibration.json`; backups in `model/v1_old/` ... `model/v4_backup/` (older), `model/v5_backup/` (4-feature predictor, the "before"), `model/v6_backup/` (5-feature predictor, "after retrain 1") |

Data: `collected/runs.csv` (current; collector output), `collected/failed.csv`, `new_preprocessed.csv` (older 71-89 URL
dataset, now only used to fill in page profiles).

## 3. How the algorithm works

1. **Collect.** For each URL x network the collector loads the page and records load time, bytes per type (document,
   script, stylesheet, image, font, xhr_fetch, media, other), request count (the model uses only total, script and image bytes plus request count).
2. **Train.** Target = `log1p(page_load_time_ms)` (load times span 0.3-90 s). Inputs = 5 page features (total bytes, script bytes, request count, image bytes, third-party request count; the last added 2026-11-01) +
   4 ratios of them (third-party share of requests, script and image share of bytes, log bytes per request; added in v7, 2026-11-11) +
   one-hot network profile. Since v7 the training data is `collected/runs.csv` plus `collected/heldout_rerun/runs.csv`. Evaluation = cross-validation **grouped by website** (5 folds x 3 repeats); a random split
   leaks because each site appears several times. Never use outcome columns (TTFB, request durations, task times) as
   inputs: that is leakage.
3. **Predict.** The API looks up the URL's stored page profile (exact, then hostname, else the global median page), or uses
   page bytes sent by the extension. Network profile is guessed from live RTT: <30 ms `No_Throttle`, <200 ms `Fast_4G`,
   else `Slow_3G`. The predictor returns a baseline load time.
4. **Savings per method.** *Lazy-load images* uses a **measured** effect: `baseline x slope[network] x image byte share x
   fraction of images cut`. The other three methods use an **estimate** `removed bytes x 8 / assumed throughput x 0.6`.
   Top 3 methods are applied; total saving capped at 70% of baseline. Each action carries `basis: "measured"|"estimate"`.
5. **Extension loop.** The extension applies the optimizations, measures load time and page weight (Resource Timing + DOM
   node count) and POSTs them to `/api/report`. With page bytes present, the model's prediction on the observed bytes is
   the "optimized" figure, so predicted vs measured is a like-for-like check of the model.

## 4. Results (website-grouped CV on the 967 runs / 279 sites the models are trained on)

| Model | R2 (log) | Mean error | Median error |
|---|---|---|---|
| Guess the median | n/a | ~12 s | n/a |
| Single tree, bytes + network (rule view only) | 0.698 | 5.0 s | 1.9 s |
| Extra Trees, 4 features (until 2026-10-31) | 0.748 | 4.5 s | 1.6 s |
| Extra Trees, 5 features (2026-11-01 to 11-10) | 0.756 | 4.4 s | 1.6 s |
| **Extra Trees, 9 inputs, v7 (current; 1,090 runs / 325 sites)** | **0.755** | **4.35 s** | **1.7 s** |

Section 10 has v7's only valid unseen-site score (held-out-2, R2 0.291 on a slow day). The rest of this section is from before v7.

- Extra Trees beat the tree in 15/15 paired folds (mean R2 gain +0.050, Wilcoxon p = 0.0001). The 7 other composition features (documents, stylesheets, fonts, XHR, media, other bytes, DOM nodes) were dropped: no change on unseen sites (dR2 +0.003, p = 0.93); script and image bytes are needed. Its `min_samples_leaf=2` was picked
  from {2, 4, 8} on an earlier CV of the same data, so the score is slightly optimistic.
- Before the 252 repeat-2 runs were added (715 runs / 277 sites) the same models scored 0.769 / 4.3 s and 0.717 / 5.2 s. The method is
  unchanged; why the new runs are harder to predict was not investigated.
- By network (tree -> Extra Trees, R2 / mean error): Slow 3G 0.91/4.0 s -> 0.92/3.3 s; Fast 4G 0.57/6.7 s -> 0.64/6.1 s;
  No_Throttle 0.44/3.9 s -> 0.53/3.6 s.
- Fast 4G is still the weakest: on the 715-run data its slowest 10% of loads (often 3-9 MB pages taking 50-90 s) averaged a 33 s error. Cause not found.
- **Prediction range (new).** `/api/predict` and `/api/report` return `range` (low-high seconds, baseline and optimized) and the dashboard shows it. The ensemble's tree-vote interval was overconfident (nominal 80% covered 67% of held-out pages), so the range is calibrated on held-out errors per network and predicted-speed bucket. Cross-fitted coverage 77.8% overall (Fast 4G 78%, No_Throttle 79%, Slow 3G 75%). Weakest: predictions >= 8 s on No_Throttle. Covers the prediction only, not the savings.
- **Importance (permutation on held-out sites, drop in R2):** network 0.98, total bytes 0.23, script bytes 0.14, request count 0.11, image bytes 0.05.
- **True held-out test (new, 2026-10-21 to 2026-11-01).** 50 websites not in training (`heldout_urls.txt`; `evaluate_heldout.py` scores them), baseline, cold cache, 1x CPU.
  - *First collection (2026-10-21, `collected/heldout/`; 119 runs / 45 sites scored):* R2 0.275 (95% CI -0.05..0.47), mean error 8.9 s, range coverage 58.8%, far below cross-validation. Slow 3G was fine (R2 0.955, 3.2 s), No_Throttle was worse than guessing (R2 -0.46), and predictions averaged x0.51 of the measured time. Median load was 10.8 s vs 4.9 s in training, with *smaller* pages. That day also had a ~45 min connection outage.
  - *Control (2026-10-30/31, `collected/control/`):* 30 training sites re-measured on the three networks (87 runs) loaded about as fast as in training (median ratio 0.96 No_Throttle, 0.71 Fast 4G, 1.03 Slow 3G; bytes unchanged), so the setup had not gotten slower. Caveat: this was not the same day as the held-out collection.
  - *Re-measurement (2026-11-01, `collected/heldout_rerun/`):* the same held-out sites on No_Throttle + Fast 4G (91 runs / 46 sites scored). Median load fell from 11.0 s to 3.1 s on No_Throttle (6.6 s to 4.7 s on Fast 4G), so 2026-10-21 was a bad-connection day. Scored on this data: **R2 0.543 (95% CI 0.22..0.71), mean error 6.0 s, median 1.4 s, range coverage 80.2% (CI 71..88)**; Fast 4G 0.755 / 4.6 s, No_Throttle 0.386 / 7.3 s. The tree scored 0.363, guessing the per-network median -0.06.
  - *Reading:* the honest accuracy on unseen sites is lower than the cross-validation 0.748 but the intervals overlap (n = 46 sites); the range is calibrated. Weak spot: loads of 8 s or more are under-predicted (x0.40, 57% coverage). Largest misses are pages that stall for reasons not in the inputs (a 10 KB gnu.org page took 66 s once; alibaba.com, techradar.com, globalnews.ca and asahi.com are slow and erratic). Slow 3G was not re-measured, so its figure is from the 2026-10-21 data only (31 runs); the throttle dominates there, so it is less sensitive to the connection.
  - *Not done:* up-weighting Slow 3G rows (weights 1, 2, 3, 5) changed nothing (CV and held-out R2 within 0.003; network is split on first), so it was not adopted. The model was **not retrained**: the 2026-10-21 runs are contaminated by the bad day, and the re-measured runs are the only clean held-out set, so they were kept out of training.
- Fast pages are over-predicted, slow ones under-predicted. Slow 3G predictions flatten near 83 s (90 s timeout). Failed loads
  were dropped, so the slowest pages are under-represented.

## 5. Findings from the analysis

1. **Old and new datasets disagree.** For 166 identical site+network pairs the bytes are identical but the old load times are
   1.8x longer (2.4x on Fast 4G). A model trained on one does not transfer to the other. The old collection script is not in
   the repo. Load time depends on the collection environment, not just bytes and network, so mapping real-world RTT onto
   the simulated profiles is risky.
2. **The "images save ~668 ms" claim was inflated by drift.** The default collector order is breadth-first, so a URL's baseline
   and `no_images` runs were a median of 71 h apart. Pages with zero image bytes still came out faster in the second run
   (39% Fast 4G, 8% No_Throttle, 2% Slow 3G).
3. **Back-to-back re-measurement (finished 2026-10-17, `collect.py --paired`, 253 pairs <1 h apart, alternating order).** The drift
   is gone (median "saving" 3% No_Throttle, 10% Fast 4G, 3% Slow 3G vs 22% / 48% / 10% before). A new **order effect** appeared:
   on the fast networks whichever run goes second is 14-19% faster whatever the variant (warm DNS/CDN/server caches); Slow 3G has none.
   Fitting `saving = a + slope x image share + c x order` gives the image slope: **Slow_3G 0.94 (90% CI 0.88-0.97, significant)**,
   Fast_4G 0.02 (-0.14..0.56) and No_Throttle 0.06 (-0.15..0.66), **both not distinguishable from zero**. So images are measurably
   costly only on bandwidth-bound links. Caveat: on Slow 3G 40% of baseline runs but only 26% of `no_images` runs timed out, and the
   lost sites are much heavier (5.7 MB vs 1.2 MB median), so that slope describes pages that load within 90 s.
4. **The byte-throughput savings estimate is unvalidated.** An early comparison called it ~15x too low for images, but that used the
   drift-inflated measurements, so no conclusion can be drawn. It is still used for scripts, fonts and media (`basis: "estimate"`).
5. **Browser byte counting is partial.** Chrome hides sizes of cross-origin responses without `Timing-Allow-Origin`; on 3 test
   pages Resource Timing disclosed 44-93% of true bytes. The API prices hidden requests at the median size of their type:
   within 3% of the true total on 2 pages, 65% too high on theguardian.com.
6. **Load time depends on the day's connection.** The same 45 held-out sites took a median 11.0 s on No_Throttle on 2026-10-21 and 3.1 s on 2026-11-01. A held-out score is only meaningful if the collection day was normal; check the median load time against the training median (4.9 s) before trusting a test run. Held-out evaluation now exists (section 4); it is small (46 sites).

## 6. What was changed (as of 2026-10-17)

- Extension sends real page weight (`pageWeight()` in `extension/content.js`); API accepts optional `page` on `/api/predict`
  and `/api/report` (`source: "browser"`).
- New `train_savings.py` -> `model/savings_calibration.json` (image effect per network from adjacent baseline/`no_images` pairs, with the
  run-order term; median bytes per request by type). The API labels each action `basis: "measured"` (Slow 3G), `"measured-weak"`
  (images on fast links, effect not distinguishable from zero) or `"estimate"` (everything else).
- `train_model.py` also exports `alo_et.joblib` (page features listed in `ET_FEATURES`, range table, permutation importance; the extension no longer counts DOM nodes); the API predicts with Extra Trees (falls back to the tree if missing) and keeps the
  tree for the readable "decision path", labelled as a simplified view. The model page shows the current tree vs Extra Trees comparison.
- `collect.py --paired`: runs a URL's variants consecutively, alternating order, so drift cancels (`plan()`).
- README, `ALO_Training_Report.md`, `run_tomorrow.bat` updated.

**GitHub:** code, docs and models were pushed to origin/main on 2026-10-16 (merged with a collaborator's "extension comparison" page).
The retrained models, the final calibration and the full dataset (`collected/runs.csv`, `failed.csv`) were committed afterwards on
2026-10-17; local-only: `collected/runs_backup_before_paired.csv`, `model/v2_backup/`, `model/v3_backup/` (safety copies).

**Data (2026-10-17):** `runs.csv` has ~2,350 rows. The models are trained on 967 baseline runs from 279 sites (715 repeat 1 + 252 repeat 2).

## 7. Open items

1. **Extension:** mechanics verified in Playwright Chromium on 2026-10-21 (injection, lazy-loading, page-weight report to the API, live runs list; 4 of 5 real loads inside the 80% range). **Not shown:** that it makes pages faster (the with/without A/B was too noisy: 6/30 timeouts, up to 10x spread within one condition, paired ratio geometric mean 1.01, n = 10), and it has not been tried in a user's desktop Chrome (`chrome://extensions` -> Load unpacked -> `extension/`). On the test day the real connection (latency ~90 ms with jitter) was far worse than any training day (median 27-31 ms), which produced one big miss (GitHub 5.1 s predicted vs 24.8 s). Reported page weight vs Chrome's true bytes: GitHub 99%, Wikipedia 94%, BBC 65%, The Guardian 27%.
2. **Measure the other methods** (script deferral, fonts, media): only ~3 sites of data; still unvalidated byte-throughput estimates.
   Use `collect.py --paired` with alternating order (the order effect matters on fast links).
3. **Images on fast links:** is the effect truly ~0 or just too small to detect (median image share is only 13% of bytes)? More pairs,
   or pages selected for high image share, would tell.
4. Investigate the Fast 4G tail and why the repeat-2 runs are harder to predict; explain the old-vs-new dataset gap (needs the
   original collection script).
5. Unseen URLs get a global-median profile unless the caller sends `page` bytes (per-site size varies from 146 KB at the 10th
   percentile to 8.2 MB at the 90th). Network profile from RTT is crude. `_apply()` in `api/main.py` is dead code.
6. Operational: the collection lost ~15 h to laptop sleep / Wi-Fi drops. For long runs set Windows to never sleep while plugged in. `collect.py --keep-awake` asks Windows not to idle-sleep; a stalled run can still hang (a control run froze for 17 h), so check the log; re-running the same command resumes. `--networks` limits a run to some profiles.
7. Held-out follow-ups: re-measure Slow 3G on a normal day; grow the held-out set beyond 46 sites; consider adding the re-measured held-out sites to training and collecting a fresh test set (the current one would then no longer be unseen); the under-prediction of loads of 8 s or more on fast links is unexplained.

## 8. Gotchas

- `python train_model.py` overwrites the files in `model/`; back them up first, and restart the API afterwards.
- A harmless NumPy/SciPy version warning appears in this environment.
- If the API is unreachable, the dashboard silently falls back to **mock data**: check the bottom-left badge says "Live (API connected)".
- The OS agent only observes and recommends; it does not change other applications' traffic. Only Windows has been tried.

## 9. Work log 2026-10-30 to 2026-11-01 (for the review)

Question driving this stretch: *is the predictor actually good on websites it has never seen?* Cross-validation said R2 0.748,
but every site in CV is still a site the collection process chose; there was no separate test. Steps, in order:

1. **Held-out collection** (2026-10-21, finished 2026-10-30): 50 sites not in `urls.txt` (`heldout_urls.txt`), baseline only, 3 networks.
   Scored with `evaluate_heldout.py`: R2 **0.275**, mean error 8.9 s, range coverage 58.8%, predictions x0.51 of measured.
   Much worse than CV, but that day's loads were twice as slow as in training (10.8 s vs 4.9 s median) with smaller pages.
2. **Was it the day or the model?** Control run (2026-10-30/31, `collected/control/`): 30 *training* sites re-measured. They loaded
   as fast as in training (ratio about 1.0), so the machine/setup had not changed. Not conclusive on its own (different day from
   the held-out run), so the held-out sites themselves were re-measured on 2026-11-01 (No_Throttle + Fast 4G): median No_Throttle
   load fell from 11.0 s to 3.1 s. **Oct 21 was a bad-connection day.** Score on the clean day: R2 **0.543** (CI 0.22-0.71), mean
   error 6.0 s, range coverage 80.2%. Honest accuracy on unseen sites = between CV and the first number, with wide intervals (46 sites).
3. **Asked: weight Slow 3G more.** Tested weights 1, 2, 3, 5 (CV and held-out): no change (R2 within 0.003). Reason: the trees
   split on network first, and Slow 3G was already the best-predicted network (held-out R2 0.955). Not adopted. The weak spots
   were No_Throttle and Fast 4G.
4. **Why are slow loads under-predicted?** On fast links, loads of 8 s or more are 182 of 713 training runs; they are heavy ad-laden
   pages (median 5.8 MB, 268 requests, 241 third-party), only 8% have slow first bytes. Tested extra inputs available at
   prediction time with grouped CV and paired folds: third-party request count helps (+0.008 R2, better in 12/15 folds, p = 0.002;
   held-out 0.543 -> 0.592); RTT at run time helps more (+0.018) but was rejected because the API already uses the same RTT to pick
   the simulated profile (latency would be counted twice). **Retrained with 5 features** (`train_model.py`; API `PageIn.third_party`;
   `extension/content.js` counts requests to other hosts). Result: CV 0.756, mean error 4.44 s, range coverage 77.6%; held-out
   (clean day) R2 0.592, 5.6 s, coverage 81.3%. Old model kept in `model/v5_backup/`, new in `model/v6_backup/`.
   Caveat: the collector counts a request as third-party when its host differs from the *listed* URL's host, so a site listed
   without `www.` that redirects to `www.` counts its own requests as third-party in training data; the extension ignores `www.`.
5. **More held-out data, started 2026-11-01 (`run_followups.sh`, sequential):** Slow 3G for the first held-out set, then 60 new random
   sites (`heldout2_urls.txt`, seed 1) on all three networks. This is the independent test of the 5th input (it was chosen after
   looking at held-out set 1). Parallel runs were avoided on purpose: they distort timings.
6. **Extension benefit** (`ab_extension.py`, to run once collection ends): same pages with / without the extension, back to back,
   alternating order, cold cache, Slow 3G and Fast 4G, half image-heavy sites; reports the geometric-mean load-time ratio with a
   bootstrap interval over sites. Replaces the earlier test (n = 10, 6/30 timeouts, ratio 1.01) that was too noisy to say anything.

New or changed files: `evaluate_heldout.py`, `compare_models.py`, `ab_extension.py`, `run_followups.sh`, `heldout_urls.txt`,
`heldout2_urls.txt`, `RETRAIN_COMPARISON.md`; `collect.py` (`--keep-awake`, `--networks`, `#` comments in URL files); `train_model.py`,
`api/main.py`, `extension/content.js` (5th input); data in `collected/heldout*/`, `collected/control/`.

**Pending (results go into `RETRAIN_COMPARISON.md` section 6):** Slow 3G on the first held-out set; held-out-2 scores for the 4- and
5-feature models; the extension A/B; decision on a final retrain that adds the normal-day held-out sites to training.

**Likely review questions and honest answers**
- *How accurate is it?* About R2 0.55-0.6, mean error ~5.5 s on unseen sites on a normal day (CV says 0.756, optimistic); the 80% range holds
  (81% on unseen sites). Best on Slow 3G, weakest on No_Throttle.
- *Why did the first test look so bad?* The collection day was slow; the same sites loaded 3.5x faster on No_Throttle later. Load time
  depends on the day's connection, which the model cannot see (the RTT input was rejected, see step 4).
- *Where does it fail?* Heavy, ad-laden pages that load slowly and erratically (e.g. a 10 KB page that stalled for 66 s once); loads
  of 8 s or more are still under-predicted.
- *Does the extension make pages faster?* Not shown yet (step 6 is the test).
- *Why not just weight Slow 3G?* It was tried; no effect, and it was not where the errors were.

**Paused 2026-11-01 22:40 (laptop closed). Superseded: see section 10 for what happened next.** The chain in `run_followups.sh` was stopped by hand. State: Slow 3G re-measurement of the first
held-out set is 48 of 49 runs done (33 loaded, 15 timed out at 90 s; only vox.com missing) in `collected/heldout_rerun/`; the 60-site
held-out-2 set (`heldout2_urls.txt`) has not started; `ab_extension.py` has not been run. The model in `model/` is the 5-feature
one (same as `model/v6_backup/`). **To resume:** keep the laptop awake and online (Windows: never sleep while plugged in), then run
`bash run_followups.sh` from the repo root. The collector skips runs already recorded, so nothing is repeated. When it ends, run
`python ab_extension.py`, then `python compare_models.py model/v5_backup model/v6_backup model` and
`python ab_extension.py --summarize`, and fill the pending table in `RETRAIN_COMPARISON.md` section 6. Runs from a day with a slow
connection should be discarded: compare the median load time with training (4.9 s) first.

## 10. Current state (2026-11-28): read this first

**What happened after 2026-11-01**

1. **Slow 3G for held-out-1 finished** (2026-11-01, 33 rows in `collected/heldout_rerun/`). Scores on the full re-measured set
   (123 runs, 46 sites, all three networks): v5 R2 0.692, v6 0.724, range coverage 79.7% for both.
2. **Held-out-2 collected 2026-11-04** (`collected/heldout2/`, 60 new sites): 97 usable runs from 48 sites, No_Throttle and Fast 4G
   only (Slow 3G stopped after 3 successes and 7 failures). **It was a slow-connection day:** median load 11.4 s unthrottled vs
   2.6 s in training (Fast 4G 12.4 s vs 4.5 s). No same-day control run exists.
3. **Retrain 2 = v7 (2026-11-11, commit `de06083`).** Added 4 ratio inputs and moved the re-measured held-out-1 runs into the training
   data (1,090 runs, 325 sites). CV R2 0.755 (v6: 0.756), mean error 4.35 s, range coverage 78.0%. The API was checked on 2026-11-28:
   it loads v7 and predicts normally (the ratios are computed in `to_frame_full`, shared by training and the API).
4. **Held-out-2 scores** (the only set no model was trained on): v5 R2 0.056, v6 0.188, **v7 0.291** (mean error 11.2 s, coverage 68%).
   By network, v7: Fast 4G 0.607, No_Throttle -0.038.
5. **Extension A/B, 2026-11-28** (`ab_extension.py --out collected/ab_extension_2026-11-28.csv`): 24 training sites, Slow 3G and
   Fast 4G, with/without the extension back to back, alternating order. The day passed a connection check first (8 training sites
   loaded at a median 1.01x their training time). The old `collected/ab_extension.csv` (one load, earlier day) is not used.
   **Result: no measurable speed-up.** Load time with/without (geometric mean, 95% CI over sites): Slow 3G 0.983 (0.913-1.035),
   Fast 4G 1.083 (0.970-1.231), 47 pairs, 1 failed load. Bytes fell only 3%: the extension removes very little (preload scanner, sites
   that already lazy-load). Details in `RETRAIN_COMPARISON.md` section 6.

**How to read the numbers (important for any write-up)**

- **v7's held-out-1 scores are leaked.** v7 trained on those 46 sites, so `compare_models.py`'s R2 0.943 (re-measured set) and 0.420
  (2026-10-21 set) for `model` must not be reported. Only held-out-2 is a valid unseen test of v7.
- **Accuracy on unseen sites depends on the day.** Normal day: R2 about 0.55-0.6 (v5/v6 on held-out-1 re-measured). Slow day: about
  0.2-0.3 (held-out-2; 2026-10-21 was similar). Cross-validation (0.755) is optimistic. The inputs describe the page, not the
  connection, so a slow day cannot be predicted. Two of three held-out collection days were slow.
- **v7 is not clearly better than v6:** same CV; the held-out-2 gain is within the noise of 48 sites on one slow day, and the
  held-out-2 data was committed together with the ratio features, so it may have been seen when they were chosen.

**Open items now (in order)**

1. Decide what to do with the extension result (no speed-up). Options: report it as a negative result; or make the extension act
   earlier (e.g. rewrite or block requests with `declarativeNetRequest` instead of editing the DOM after the preload scanner has run)
   and re-test with the same A/B script.
2. A clean final test: fresh unseen sites, collected on a day that passes the connection check, used for no decision; score v6 and v7.
3. Copy `model/` to a correctly named folder (e.g. `model/v7/`) before any further retrain.
4. Measure the other optimization methods (scripts, fonts, media) with `collect.py --paired`; they are still unvalidated estimates.
5. Earlier open items in section 7 still apply.

**Connection check** (do this before any collection): load ~8 training sites unthrottled, compare with their median training
load time; continue only if the median ratio is near 1.0.
