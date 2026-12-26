# ALO - Adaptive Latency Optimization

Predicts how long a web page takes to load from its size and the network it is loaded on, estimates what load-reduction
methods (lazy loading, script deferral, ...) would save, and applies some of them live in Chrome through an extension.
A dashboard shows predictions next to the load times measured in the browser.

> Status (2026-12-26): research prototype. Current predictor = **v7** (Extra Trees, 9 page inputs + network) trained on 1,090 page loads of
> 325 websites. There are three Chrome extensions (JavaScript, Rust/WebAssembly, LLM-guided). In our tests none of them made live pages
> measurably faster. Accuracy on unseen websites is well below cross-validation and depends on the day's connection (section 7).
> Scaling predictions by a **day speed factor** measured on 5 reference sites fixes most of the error on slow days, with no retraining; a
> frozen rule for it awaits a test on a new day (below). Hand-over notes are in section 9; a self-contained summary for newcomers is in
> `HANDOFF.md`; all model scores are in `RETRAIN_COMPARISON.md`.

**Main results**

| Question | Result |
|---|---|
| Can load time be predicted from page content? | Yes on similar sites: R2 0.76 (cross-validated by website) |
| Does it hold on new websites? | Partly: R2 0.29 on 48 unseen sites (a slow day; about 0.55-0.6 on a normal day), but the fast-to-slow ranking holds (Spearman 0.80) |
| Does removing images help? | On Slow 3G, about 51% on image-heavy pages. No reliable effect on faster links |
| Does the JavaScript extension make loads faster (paired A/B, 24 sites)? | No measurable change (load time ratio 1.031, 95% CI 0.955-1.110) |
| Does the JavaScript extension improve Speed Index? | No measurable change (+0.8%, p = 0.69, 25 sites) |
| Does letting an LLM choose the strategy help? | No, it was slower (+9.5% Speed Index, p = 0.039, 25 sites) |
| Is the Rust/WebAssembly build faster than JavaScript? | 21% less script time on a stress page; no measurable difference on 39 live sites |

All extension results were measured **before ad and analytics blocking was added** (section 4).

## Latest results (2026-11-28 to 2026-12-01)

Full log with all numbers: `HANDOFF.md` section 11.

**Does the extension make pages faster? No measurable effect.** Paired A/B test (`ab_extension.py`): 24 websites, each loaded with
and without the extension back to back, alternating which goes first, cold cache, on a day whose connection matched training.
96 loads, 1 failure, 47 complete pairs. Raw data: `collected/ab_extension_2026-11-28.csv`.

| Network | Pairs | Load time with / without extension (geometric mean) | 95% CI (bootstrap over sites) | Sites faster with extension |
|---|---|---|---|---|
| Slow 3G | 24 | 0.983 (1.7% faster) | 0.913 - 1.035 | 42% |
| Fast 4G | 23 | 1.083 (8% slower) | 0.970 - 1.231 | 39% |
| All | 47 | 1.031 | 0.955 - 1.110 | 40% |

Both intervals include 1.0. Bytes transferred fell only 3%, so the extension removes very little. The likely reasons are that
Chrome's preload scanner fetches images and scripts from the raw HTML before the content script can mark them lazy, and that many
sites already lazy-load. One site gained clearly (adidas.com, 0.48 on Slow 3G); the largest losses were on Fast 4G (pypi.org 3.17x).
Measured on the `load` event, not LCP.

**How accurate is the predictor on websites it has never seen?**

| Test | R2 (log) | Notes |
|---|---|---|
| Cross-validation, grouped by website (v7) | 0.755 | optimistic |
| Held-out sites, normal-connection day (v6, 46 sites) | 0.72 | all three networks; 0.59 on the two fast networks only |
| Held-out sites, slow-connection day (v7, 48 sites) | 0.29 | the only set v7 has not trained on |

Load time depends on the day's connection, which the model cannot see. Before any collection run `python check_connection.py`
(it loads a few training sites and refuses when the day is slow, memory is low or the laptop is on battery).

**Where does the error come from? Mostly the day, not the page.** Every training site was loaded 2-3 times on Fast 4G
(`collected/fast4g_repeats/`, 770 loads, 2026-11-29 and 2026-12-01; `fast4g_median.py`). Two loads of the same page on the **same
day** agree closely (R2 0.88; only 8% differ by more than 2x), while loads on **different days** agree much less (R2 0.55; 35% differ by
more than 2x). Predicting a site's typical (median) load instead of one load helps only a little (+0.03 R2), and training on medians adds
nothing, so the model was not retrained. A physics input (bytes / bandwidth) and a separate model per network did not help Fast 4G either.

**Day speed factor: correcting for the day without retraining** (`evaluate_day_factor.py`). Load 5 reference websites on the same
network, measure f = median(actual / predicted), and scale the day's predictions by f. Tested with the frozen v6 model on the three
recorded held-out days; the reference sites are never scored; 200 random draws:

| Day | Network | R2 without -> with correction | Predictions within 2x |
|---|---|---|---|
| 2026-10-21 (slow) | No_Throttle | -0.41 -> **0.47** | 16% -> 60% |
| 2026-11-04 (slow) | No_Throttle | -0.25 -> **0.62** | 24% -> 65% |
| 2026-10-21 / 11-04 (slow) | Fast 4G | 0.53 / 0.59 -> **0.59 / 0.68** | 62% / 69% -> 64% / 73% |
| 2026-11-01 (normal) | Fast 4G | 0.77 -> 0.70 | 78% -> 72% |

It fixes slow days but costs a little on normal days (a factor from 5 sites is noisy). The reference loads must be on the same network
as the prediction (one unthrottled factor applied to all networks made Slow 3G much worse). **Frozen rule (2026-12-01):** apply f only
if f < 0.67 or f > 1.5. It was designed on these three days, so it still needs a test on a new day with new sites; steps in
`HANDOFF.md` section 11.6. Not yet in the API.

## 1. What is in this repo

| Part | Files | What it does |
|---|---|---|
| Data collector | `collect.py`, `urls.txt` | Loads URLs in headless Chromium (Playwright) under simulated networks / CPU / cache / blocking variants and records timings, bytes, CPU. |
| Training / evaluation | `train_new.py`, `train_model.py`, `train_savings.py` | `train_new.py` evaluates models on `collected/runs.csv`; `train_model.py` exports the model the API uses; `train_savings.py` writes `model/savings_calibration.json` (measured image effect per network, used for the per-method savings). |
| **Contextual-bandit visual-loading experiment** | `contextual_bandit/` | Visits domains from `page_runs_clean.csv`, measures screenshot-based Speed Index approximation for three client-side request-order policies, trains a contextual bandit, logs the loss curve, and writes a research report. Lower SI is better. |
| Legacy training (first dataset) | `clean.py`, `train_tree.py`, `train_v2.py`, `train_all.py`, `new_preprocessed.csv`, `page_runs*.csv` | Original 71-site experiments. `train_all.py` produced `reports/results.json` and the `reports/fig_*.png` figures (old data only). |
| API + dashboard | `api/main.py`, `ui/` | FastAPI serves predictions at `/api/*` and the dashboard at `/`. |
| **OS agent** | `agent/telemetry.py`, `agent/tray.py`, `agent/alo_agent.pyw` | Background Windows agent with a tray On/Off switch. Measures the network of **every** application (no browser needed) and feeds the dashboard's *OS Agent* page. See section 4b. |
| Browser extension (JavaScript) | `extension/` | Chrome MV3 extension: applies fixed-rule optimizations to pages you open and reports measured load time to the API. |
| **Browser extension (Rust/WebAssembly)** | `extension_rust/` | Port of the same extension, with build script, tests and benchmark. Load `extension_rust/ext/`. See its `README.md`. |
| **LLM strategy advisor** | `llm_strategy_extension/` | Separate extension and local service in which an LLM picks one of four strategies per page. Needs a Groq API key. See its `README.md`. |
| **Rust vs JavaScript study** | `extension_rust/sitespeed/` | sitespeed.io comparison of no extension, JavaScript and Rust on live sites: `run.py`, `analyze.py` and the result CSVs. |
| **Speed Index study** | `reports/safe_domain_speed_index/` | Lighthouse comparison of no extension, the JavaScript extension and the LLM advisor on 25 domains. Start with `summary.md`. |
| Paired load-time test | `extension_comparison.py`, `COMPARISON_README.md` | Loads each site with and without the JavaScript extension. |
| **Browser link-prefetch experiment** | `extension/content.js`, `extension/background.js`, `/prefetch.html`, `api/main.py` | Locally fetches eligible same-origin links on any HTTP(S) page and records click-to-load observations. Does not require Kubernetes or Redis. |
| Legacy HTTP/3 scheduling simulator | `experiments/http3_drp/simulate.py` | Earlier synthetic resource-order experiment; it is separate from the active Speed Index contextual-bandit experiment. |
| Reports | `ALO_Training_Report.md` (current), `HANDOFF.md`, `reports/ALO_Training_Report_v1_71sites.md` (old) | Background and limits. Read `ALO_Training_Report.md` first; section 7 below has the newest results. |
| Saved models | `model/alo_et.joblib` (**predictor** used by the API: v7 Extra Trees, 9 page inputs + network, with the calibrated prediction range), `model/alo_tree.joblib` (single tree, used only for the readable rules / decision path), `model/url_profiles.json`, `model/savings_calibration.json`, `model/alo_extratrees.joblib` (old, not wired in), `model/v1_old/` ... `model/v6_backup/` (previous exports; `v5` = 4 inputs, `v6` = 5 inputs). **`model/v7_backup/` is a copy of v6** taken before the v7 retrain, not v7 itself. | |
| Evaluation | `evaluate_heldout.py`, `compare_models.py`, `ab_extension.py`, `fast4g_median.py`, `evaluate_day_factor.py`, `RETRAIN_COMPARISON.md` | Score models on held-out websites; extension with/without A/B test; same-day repeat analysis; day speed factor test (holds the frozen rule); record of every model version and its scores. |
| Helpers | `start_alo.bat`, `run_tomorrow.bat`, `check_connection.py`, `run_fast4g_repeats.bat` | Start the API; run the long data collection + retrain; pre-collection check (connection, memory, power); Fast 4G repeat collection + analysis. |

## 2. Setup

Python 3.12 on Windows was used. From the project folder:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium     # only needed for collect.py
```

`scikit-learn`/`scipy` print a harmless NumPy-version warning in the original environment (NumPy 2.4 with SciPy 1.13).
If it bothers you, install `numpy<2.3`.

## 3. Run the dashboard + API

```
python -m uvicorn api.main:app --reload --port 8000      # or double-click start_alo.bat
```

Open http://localhost:8000. The bottom-left of the dashboard says "Live (API connected)" when it is talking to the real
backend. If the API is unreachable the UI silently falls back to **mock data** (`ui/api.js`), so check that badge and that
the Model page shows 1,090 runs / 325 sites.

### Browser link-prefetch experiment (no Kubernetes)

Start the same local API with `start_alo.bat`, then open <http://localhost:8000/prefetch.html>. Reload the unpacked
extension from `chrome://extensions`, enable **Prefetch likely content links**, and visit an HTTP(S) page. Eligible
same-origin links are fetched in the background, with at most three requests active at once; dynamically added links are
also queued. Common ad/sponsored containers and action URLs are skipped. Click links to collect treatment trials. Turn
the option off and reload the source page for control trials. Results are stored locally in
`collected/browser_prefetch_events.json` for seven days
(up to 2,000 events), with per-site and overall median comparisons. Chrome controls whether a prefetched response can be
reused because of site cache headers or browser policies, so a completed fetch does not guarantee that clicking avoids
all network traffic.

API endpoints (`api/main.py`):

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | model metrics |
| `GET /api/system` | live CPU/RAM/RTT of this machine and the network profile guessed from RTT |
| `POST /api/predict` `{url, profile?, disabled?, min_saving_ms?, page?}` | baseline prediction + per-method savings. `page` = `{bytes:{type:n}, unknown:{type:count}, requests}` is the real page weight seen by the browser; when present it replaces the stored/median profile (`source: "browser"`). |
| `POST /api/report` `{url, load_ms, stats, disabled, page?}` | called by the extension after a page load; stored with predicted vs measured. With `page`, the model's prediction on the observed bytes is the "optimized" figure, so predicted vs measured is a like-for-like check of the model. |
| `GET /api/live?after=<id>` | runs reported by the extension (the dashboard polls this) |
| `GET /api/methods`, `GET /api/model` | info pages |


## 4. Browser extensions

| Extension | Folder to load | How it decides | Needs |
|---|---|---|---|
| JavaScript | `extension/` | fixed rules | nothing; the API (section 3) adds predictions |
| Rust/WebAssembly | `extension_rust/ext/` | the same fixed rules | nothing; the API adds predictions |
| LLM advisor | `llm_strategy_extension/chrome_extension/` | an LLM picks one of four strategies, or you do | its own local service and a Groq API key for LLM picks |

1. Chrome -> `chrome://extensions` -> turn on Developer mode -> **Load unpacked** -> pick the folder above.
2. **Load only one at a time**; otherwise they all act on the same page.
3. After changing any file, press reload on the extension and then reload the page.

The compiled Rust module is committed, so Rust is only needed if you change `extension_rust/src/` (then run `build.sh`).

**What the JavaScript and Rust extensions do**

| Action | Detail | Default |
|---|---|---|
| Lazy-load images and iframes | skips images that are already loaded, high priority, or have their own `loading` setting | on |
| Do not preload video/audio | skips autoplay media | on |
| Preconnect Google Fonts | only on pages that use them | on |
| Block ads and analytics | see below | on |
| Delay analytics/ad scripts | host list in `defer_main.js`; mostly matters when blocking is off | on |
| Prefetch same-origin links | needs the API | off |

These rules use no AI. The Extra Trees model only predicts the load time shown in the popup and dashboard; it does not
choose optimizations. With the API running, the badge shows `-NNN` (predicted ms saved); a red `!` means the API is not
running. Measured loads are appended to `collected/live_runs.jsonl`.

**Ad and analytics blocking (added 2026-12-25, all three extensions).** `rules.json` lists the blocked third-party hosts
and Chrome's `declarativeNetRequest` blocks the requests. The popup checkbox **Block ads & analytics** (`block.js`) turns it off if a site breaks. It
does not block ads served from the site's own domain. Its effect on load time **has not been measured**. To reproduce the
published extension results, use the JavaScript and LLM extensions from commit `37d52e9`, and turn blocking off in the Rust one.

**Limits.** Chrome's preload scanner may request images and scripts before an extension can change them, so savings are
partial. The live dashboard measures only the optimized load, so its "actual vs predicted" is not an A/B test.

**Checks done so far.** The mechanics were verified in Playwright Chromium (2026-10-21, section 9 item 5) but **not yet in a user's desktop
Chrome**. A paired A/B test of the JavaScript extension (2026-11-28, `ab_extension.py`) found no measurable speed-up (section 9 item 5).
The optimizations are applied without the API; only the report to the dashboard needs it.

## 4b. OS agent (system-wide, runs in the background)

ALO as a background service of the laptop instead of an app the user opens. It lives in the system tray
(`ALO enabled` switch, `Open dashboard`, `Start with Windows`, `Quit`). While enabled it samples every 5 s:

- system CPU/RAM, download/upload rate, round-trip time to a public host, and the network profile that implies;
- which applications hold open internet connections (from `psutil`, no admin needed) and the **real TCP connect time**
  to each application's servers (probed every 15 s, at most 12 probes).

```
pip install -r requirements.txt            # includes pystray + pillow
pythonw agent\alo_agent.pyw                 # no console window; errors go to collected/agent_log.txt
python -m agent.tray                       # same, with a console (for debugging)
```

The agent starts the API/dashboard on port 8000 if nothing is serving there, so do not start uvicorn separately
(the API process hosts the sampler, `Telemetry` in `agent/telemetry.py`). Open http://localhost:8000/#agent (or the tray
icon) for the *OS Agent* page. The switch there and the tray switch are the same setting (`agent_state.json`);
OFF means nothing is sampled at all. Endpoints: `GET /api/agent/status`, `GET /api/agent/series`, `POST /api/agent/toggle`.

Output (for training on real data, git-ignored because it names this machine's applications):
`collected/os_telemetry.csv` (one row per sample: profile, RTT, CPU, RAM, throughput, number of apps/connections) and
`collected/os_apps.csv` (per application: connections, connect time). Privacy by design: only process names and aggregate
numbers are saved; no URLs, no remote IPs, no traffic content.

### Live demo

```
python demo.py                 # opens the dashboard + 4 websites, downloads a 10 MB test file, prints live readings for ~60 s
python demo.py --no-browser    # console only
```

It starts the agent if needed, shows the throughput spike and which applications are online, then flips the switch OFF to
show that sampling stops, and ON again. The download is from speed.cloudflare.com.

**What it does not do (yet):** it observes and recommends; it does not change other applications' traffic. Optimizing
traffic system-wide would need a local proxy (HTTPS would need a root certificate) or Windows network settings
changes with admin rights. Per-application *throughput* is not measured (Windows needs ETW/admin for that); the
agent uses connection counts and connect time instead. Only Windows has been tried; the registry autostart is Windows-only.

## 5. Data

| File | Rows | Notes |
|---|---|---|
| `collected/runs.csv` | ~2,350 | **Main training data.** Output of `collect.py`. Training uses only `variant=baseline`, `cpu_1x`, `cold` cache, success, >1 request, >100 ms: 967 runs (715 repeat 1 + 252 repeat 2), 279 sites. Other rows are the `no_images` variant (~1,100, of which ~250 are back-to-back pairs) and small samples of other variants/CPU/cache. |
| `collected/heldout_rerun/runs.csv` | 126 | 46 held-out sites re-measured 2026-11-01 (normal day). **Since v7 also training data** (`train_model.py` appends it): 967 + 123 = 1,090 runs, 325 sites. |
| `collected/heldout/`, `collected/heldout2/`, `collected/control/` | | Held-out set 1 (2026-10-21, slow day), held-out set 2 (60 new sites, 2026-11-04, slow day; the only set no model has trained on), control re-measurement of 30 training sites. |
| `collected/fast4g_repeats/` | 770 + 51 failed | Training sites loaded 2-3 times on Fast 4G (191 loads 2026-11-29, 579 on 2026-12-01). Stopped at 821 of 975 on purpose (enough for the analysis; more tuning on these sites would overfit). Not used for training. `collected/fast4g_repeats_partial_2026-11-28/` is a first attempt that froze (low memory); kept for the record, not used. |
| `collected/ab_extension_2026-11-28.csv` | 96 | Extension A/B test. (`collected/ab_extension.csv` is one load from an earlier day, not used.) |
| `collected/failed.csv` | ~400 | Failed runs (timeouts, resets); not used for training. |
| `new_preprocessed.csv` | 801 | First dataset (89 URLs x 3 networks x 3 repeats, collected 2026-09-26). Now only used for page profiles of URLs the new collector missed. |
| `page_runs.csv`, `page_runs_clean.csv`, `network_requests.csv` | | Raw inputs of the first dataset. `network_requests.csv` (46 MB) is git-ignored; ask the owner if you need it. The script that produced the first dataset is **not** in this repo. |
| `urls.txt` | 325 | URL list for the collector. |

Training uses only `variant=baseline`, `cpu_1x`, `cold` cache, successful runs with more than 1 request and more than 100 ms:
**1,090 runs, 325 sites** (406 No_Throttle, 398 Fast_4G, 286 Slow_3G).

Networks are simulated with Chrome DevTools throttling: `No_Throttle`, `Fast_4G` (40 ms, 9 Mbit/s), `Slow_3G` (400 ms, 400 kbit/s).

### Collecting more data

```
python collect.py --quick --repeats 1                       # baseline + no_images, cpu_1x, cold
python collect.py --variants no_third_party_scripts,no_fonts,no_media --cpus cpu_1x --caches cold --repeats 1
python collect.py --variants baseline --cpus cpu_1x --caches cold --repeats 2
```

- **Measuring a variant's effect (e.g. image blocking): use `--paired`.** The default order is breadth-first, which puts a URL's baseline and variant runs ~71 h apart and makes drift look like savings (section 8). `python collect.py --paired --variants baseline,no_images --cpus cpu_1x --caches cold --repeats 2 --limit 120` runs both variants of each URL + network back to back, alternating which goes first (`plan()` in `collect.py`). Repeat 1 is already in `runs.csv` (skipped), so this adds repeat 2. Roughly 120 sites x 3 networks x 2 variants = 720 runs, about 3 to 6 hours (median 7-8 s per run unthrottled/4G, 26 s on Slow 3G). `train_savings.py` switches to these adjacent pairs automatically once 100 sites have them.
- Resumable: finished combinations are skipped. It waits (and logs) when the internet is down, and never records offline failures as data.
- Slow. A full run of every combination is ~58,000 runs (days). Slow 3G pages take up to 90 s each and often time out.
- Keep the laptop plugged in, awake and online. `run_tomorrow.bat` runs the 2nd and 3rd commands, then `train_new.py` and `train_model.py`.
- **Run `python check_connection.py` first.** Two held-out days were 3-4x slower than training and one collection froze when memory ran
  out (WSL took ~8.5 GB). Close heavy programs (Docker / WSL, games) while collecting; they slow page loads and distort the data.
- All the machine's load affects timings: close other heavy apps while collecting, and say which machine collected what.

## 6. Training

```
python train_new.py       # evaluation only: prints R2/error for several models, per-network results
python train_model.py     # exports model/alo_et.joblib, model/alo_tree.joblib, model/url_profiles.json (restart the API afterwards)
```

- Target: `log1p(page_load_time_ms)`. Evaluation: **cross-validation grouped by website** (5 folds, repeated 3 times); a site is never in both train and test. Never use a random split: each site appears several times and it leaks.
- Exported models (`train_model.py`): **Extra Trees** (300 trees, `min_samples_leaf=2`) on 9 page inputs + network profile, which does the predicting. The inputs are `ET_FEATURES`: total bytes, script bytes, request count, image bytes, third-party request count (v6, 2026-11-01), plus 4 ratios computed from them (v7, 2026-11-11): third-party share of requests, script share and image share of bytes, log bytes per request. Earlier, 7 other collected composition features were dropped (no change on unseen websites, paired dR2 +0.003, p = 0.93, while dropping script or image bytes did hurt). Since v7, `train_model.py` also appends `collected/heldout_rerun/runs.csv` to the training data; and the single decision tree on `total_network_bytes` + network profile (more features did not help a *single* tree), kept because its rules are readable. On the same 15 grouped folds Extra Trees beat the tree in 15/15 (paired dR2 +0.050, Wilcoxon p = 0.0001). `min_samples_leaf` was chosen from {2, 4, 8} on that same CV, so its score is slightly optimistic.
- Do not use outcome columns measured during the load (request durations, TTFB, task time) as inputs: that is leakage and inflated R2 by 0.12 to 0.17 in the first study. TTFB gives R2 0.80 in `train_new.py` but is unusable for "predict before loading".
- `train_model.py` overwrites `model/alo_et.joblib` and `model/alo_tree.joblib`. Copy the old ones to a new backup folder first.

## 7. Current results

**Summary (2026-11-28; full tables in `RETRAIN_COMPARISON.md`).**

| Model | CV R2 (log) | CV mean error | Held-out-2 R2 (only valid unseen test of v7; slow day) | Held-out-2 mean error |
|---|---|---|---|---|
| Median guess | n/a | 12.1 s | | |
| Decision tree, bytes + network (rule view) | 0.698 | 5.0 s | | |
| v5: Extra Trees, 4 inputs | 0.748 | 4.46 s | 0.056 | 12.6 s |
| v6: Extra Trees, 5 inputs | 0.756 | 4.44 s | 0.188 | 12.2 s |
| **v7: Extra Trees, 9 inputs (current, 1,090 runs / 325 sites)** | **0.755** | **4.35 s** | **0.291** | **11.2 s** |

- **What to report as accuracy on unseen websites:** about R2 0.55-0.6 on a normal-connection day (v5/v6 on the re-measured
  held-out-1 set, 2026-11-01), about 0.2-0.3 on a slow-connection day (held-out-2, 2026-11-04: median unthrottled load 11.4 s vs
  2.6 s in training). Cross-validation is optimistic. The model cannot see the day's connection quality.
- **Do not report v7's held-out-1 scores** (R2 0.94 on the re-measured set): v7 was trained on those sites, so they are leaked.
- v7 is not better than v6 in cross-validation; its held-out-2 gain is within the noise of one slow day and 48 sites.

The rest of this section is the history up to v6 (2026-10/11), kept for reference.

### Load-time prediction (cross-validation grouped by website, 1,090 runs)

| Model | R2 (log) | Mean error | Median error |
|---|---|---|---|
| **Extra Trees (exported predictor)** | **0.755 +/- 0.032** | 4.3 s | 1.7 s |
| Single decision tree (exported rule view) | 0.692 | 5.1 s | |

| Network (Extra Trees) | Runs | R2 (log) | Mean error | Median error |
|---|---|---|---|---|
| No_Throttle | 406 | 0.53 | 3.8 s | 1.3 s |
| Fast_4G | 398 | 0.67 | 5.6 s | 2.0 s |
| Slow_3G | 286 | 0.93 | 3.3 s | 1.8 s |

The API also returns an 80% `range`. Its cross-fitted coverage is 78% (Fast 4G 79%, No_Throttle 79%, Slow 3G 76%).

### Unseen websites (`collected/heldout2/`, 97 runs, 48 sites)

R2 0.29, mean error 11.2 s, median error 5.4 s, 51% of predictions within a factor of two, 80% range covers 68%, Spearman
0.80. These pages are heavier than the training pages (median 3.9 MB vs 1.9 MB), and loads of 8 s or more are predicted at
about 0.43 times their real value. Use the model to rank pages, not for exact times on new sites. Only 3 of the runs are
Slow 3G.

```
python evaluate_heldout.py collected/heldout2/runs.csv
```

### Extensions (measured without ad blocking)

| Study | Sites | Result |
|---|---|---|
| Load time, JavaScript extension vs none | 25 | 148 ms faster (5.6%), not significant (p = 0.16) |
| Load time, JavaScript extension vs none, paired A/B (`ab_extension.py`, back to back, alternating order) | 24 | ratio 1.031 (3% slower), 95% CI 0.955-1.110, 47 pairs; Slow 3G 0.983, Fast 4G 1.083 |
| Lighthouse Speed Index, JavaScript extension vs none | 25 | +15 ms (+0.8%), p = 0.69 |
| Lighthouse Speed Index, LLM advisor vs none | 25 | **+255 ms (+9.5%), slower**, p = 0.039 |
| Extension script time on a stress page | - | JavaScript 532 ms, Rust 419 ms (21% less) |
| LCP on live sites, Rust vs JavaScript | 39 | +48 ms (+2.6%), p = 0.56 |
| Extension CPU on live sites, Rust vs JavaScript | 39 | medians 122 vs 132 ms, median paired difference +6.6 ms, p = 0.24 |

Differences are medians of per-site paired differences; p is a two-sided Wilcoxon signed-rank test. Each extension uses about 4%
of a page's main-thread CPU time, which is why a faster build does not change LCP.

### Predictor details and held-out history (up to 2026-11)

Per network (same folds, R2 / mean error): single tree Slow 3G 0.91 / 4.0 s, Fast 4G 0.57 / 6.7 s, No_Throttle 0.44 / 3.9 s; **Extra Trees** Slow 3G 0.92 / 3.3 s, Fast 4G 0.64 / 6.1 s, No_Throttle 0.53 / 3.6 s. Fast 4G stays the weakest: its slowest 10% of loads (often 3-9 MB pages that took 50-90 s) still average a 33 s error (measured on the 715-run data), and the cause is not investigated.
The model trained on the first dataset transfers badly to the new data (R2 0.48), so do not mix the datasets blindly.
**Prediction range (new).** The API returns `range` (low-high seconds for `baseline` and `optimized`) and the dashboard shows "Likely between A and B s". The ensemble's own tree-vote spread was overconfident (its nominal 80% interval covered only 67% of held-out pages), so the range comes from held-out errors: the 10th-90th percentile of log1p(actual) - log1p(predicted) per network, with separate bands for predicted <3 s / 3-8 s / >=8 s on Slow 3G and Fast 4G and one band for No_Throttle. Cross-fitted coverage (bands fitted on other websites' errors, tested on held-out ones) is **77.8% overall** (Fast 4G 78%, No_Throttle 79%, Slow 3G 75%), slightly under the 80% target. Typical widths: actual time within about x0.38 to x2.55 of the prediction on Fast 4G, x0.37 to x2.82 on No_Throttle, x0.61 to x1.55 on Slow 3G (3-8 s predictions). The weakest case is a prediction of 8 s or more on an unthrottled link (rare, heavy-tailed). The range covers the prediction only, not uncertainty in the savings. Slow 3G ranges can exceed the 90 s timeout that censors the training data.
**Held-out websites (2026-11, scores of the 4-feature v5 model; held-out-1 is now part of v7's training data).** 50 sites outside the training set, scored by `python evaluate_heldout.py [runs.csv]` (data in `collected/heldout/`, `collected/heldout_rerun/`). A first collection on 2026-10-21 gave R2 0.275, but that was a bad-connection day (median load 10.8 s vs 4.9 s in training). Re-measured on 2026-11-01 (No_Throttle + Fast 4G, 46 sites, 91 runs): **R2 0.543 (95% CI 0.22-0.71), mean error 6.0 s, median 1.4 s, 80% range covered 80.2%** (Fast 4G 0.755, No_Throttle 0.386). That is lower than the cross-validation figure above, with overlapping intervals. Loads of 8 s or more are under-predicted (x0.40). Slow 3G was only measured on the bad day (R2 0.955, 31 runs). Check a test day's median load time against training before trusting it. Details in `HANDOFF.md` section 4.

**Importance.** Permutation importance on held-out websites (drop in R2 when the input is shuffled): network 0.98, total bytes 0.23, script bytes 0.14, request count 0.11, image bytes 0.05. The dashboard shows these (impurity importance over-rated features such as the DOM node count).
Full details: `ALO_Training_Report.md`.

Earlier models and their scores are in `RETRAIN_COMPARISON.md`. `HANDOFF.md` and `ALO_Training_Report.md` give more
background; where their numbers differ from this section, this section is newer.

## 8. Measured effect of blocking images (`no_images` variant)

795 paired runs (same URL + network, baseline vs images blocked): median load time change -668 ms (Fast 4G -1,239 ms,
Slow 3G -587 ms, No_Throttle -396 ms). This is an upper bound (images are removed, not compressed). The other variants
(third-party scripts, fonts, media) have only 3 sites of data so far.

**Those raw medians are inflated by drift.** The collector runs breadth-first, so a URL's `no_images` run happened a median
of 71 h after its baseline run. Pages with no image bytes at all (the control group) still came out faster in the second
run: 39% on Fast 4G, 8% on No_Throttle, 2% on Slow 3G. `train_savings.py` therefore fits `saving = offset + slope x
image byte share` per network and keeps only the slope (90% CI from a bootstrap over websites). That first fit, on the
71 h-apart pairs, gave slopes of 0.95 (Slow 3G), 0.50 (Fast 4G) and 0.30 (No_Throttle), but with a 0.40 / 0.17 offset on the
fast networks, i.e. mostly drift.

**Back-to-back re-measurement (2026-10-17).** `collect.py --paired` collected 253 adjacent pairs (<1 h apart, alternating
which variant goes first; 95 No_Throttle, 96 Fast 4G, 62 Slow 3G). Two things showed up:

1. The drift disappears: the median "saving" falls to 3% (No_Throttle), 10% (Fast 4G) and 3% (Slow 3G), against 22% / 48% / 10% for the 71 h pairs.
2. **On the fast networks, whichever run goes second is 14-19% faster whatever the variant** (warm DNS / CDN / server caches).
   Slow 3G has no such effect (0.001). `train_savings.py` therefore fits `saving = a + slope x image share + c x (no_images ran second)` and keeps the slope:

| Network | Pairs | Slope | 90% CI | Order effect c | Verdict |
|---|---|---|---|---|---|
| Slow_3G | 62 | 0.94 | 0.88-0.97 | 0.00 | significant: removing images saves about their byte share |
| Fast_4G | 96 | 0.02 | -0.14-0.56 | 0.14 | not distinguishable from zero |
| No_Throttle | 95 | 0.06 | -0.15-0.66 | 0.19 | not distinguishable from zero |

So the data supports an image saving only on bandwidth-bound links. On fast links the effect may be small, or the sample
(median image share only 13% of the bytes) may be too small to see it; the intervals are wide. The API uses the point
estimates and labels the fast-network savings `basis: "measured-weak"` (Slow 3G is `"measured"`).

**Selection bias on Slow 3G:** 40% of baseline runs but only 26% of `no_images` runs failed (90 s timeouts), and the sites
that dropped out are much heavier (median 5.7 MB vs 1.2 MB). The Slow 3G slope therefore describes pages that load within
90 s; for heavy pages the true effect is probably larger but cannot be measured this way.

## 9. Known issues and suggested next work

1. **Savings shown per method are not tree output.** *Lazy-load images* uses the measured effect (section 8: solid on Slow 3G, `measured-weak` on fast links); the other three methods still use `removed bytes / assumed throughput * 0.6` in `api/main.py` (`ACTIONS`, `THROUGHPUT_BPS`, `basis: "estimate"`). Replace them with measured effects once those variants exist for many sites, collected with `--paired` and alternating order. The byte-throughput formula was never validated against measurements (the earlier "far too low" comparison used drift-inflated data), so treat those three as unproven.
2. **Run the other variants and repeats 2-3** across all URLs (`run_tomorrow.bat`), then re-run `train_new.py` / `train_model.py` and refresh the report and `reports/fig_*.png` (the figures and `reports/results.json` still describe the old dataset; `train_all.py` reads the old `new_preprocessed.csv` and needs the same adapter `train_new.py` has).
3. **Unseen URLs get a median page profile** in the API unless the caller sends `page` bytes. The extension now does (`pageWeight()` in `extension/content.js`, Resource Timing), but Chrome hides the size of cross-origin responses without `Timing-Allow-Origin`, so only 44-93% of the true bytes were disclosed on the 3 pages tried. The API prices hidden requests at the median size of their type; the result was within 3% of the CDP total on 2 pages and 65% too high on theguardian.com (many tiny trackers). Untested inside Chrome itself, only the same code run through Playwright.
4. **Network profile is guessed from RTT** (`network_profile()` in `api/main.py`: <30 ms = No_Throttle, <200 ms = Fast_4G, else Slow_3G). That is crude.
5. **Extension: mechanics verified, benefit unproven** (see below) and its optimizations are partial (section 4). **Paired A/B, 2026-11-28** (`ab_extension.py`: 24 sites, Slow 3G + Fast 4G, back to back, alternating order, normal-connection day; `collected/ab_extension_2026-11-28.csv`): **no measurable speed-up.** Load time with/without: Slow 3G 0.983 (95% CI 0.913-1.035), Fast 4G 1.083 (0.970-1.231), 47 pairs; bytes fell only 3%. Details in `RETRAIN_COMPARISON.md` section 6. The dashboard's Optimizations page toggles do not control the extension (popup toggles do). **Next step:** measure the ad-blocking version (added 2026-12-25) against no extension with paired, repeated runs; all extension results above were measured without blocking.
**Extension test (2026-10-21, Playwright Chromium with the unpacked extension loaded; not tested in the desktop Chrome of a user).** Mechanically it works: the content script and the page-world script inject on real pages (BBC, GitHub, The Guardian, Wikipedia, Hacker News), `loading="lazy"` is set on images and iframes (GitHub 24 of 24 images, The Guardian 104 of 118), the page-weight report reaches `/api/report`, and the runs appear in the dashboard's live list with a prediction and range. Four of the five real loads landed inside the 80% range; the fifth (GitHub: predicted 5.1 s, measured 24.8 s) happened while the connection was far worse than in training (latency to public hosts ~90 ms with jitter up to 185 ms versus a median of 27-31 ms on every training day; GitHub took 35-61 s unthrottled that day against 0.9-3.3 s in training), so that miss is the network, not the model. **Whether the extension speeds pages up is not shown:** a with/without A/B (5 pages x 3 reps, cache disabled, alternating order) was too noisy to conclude anything (6 of 30 loads timed out; the same page varied up to 10x within one condition; paired ratio extension/plain: median 1.25, geometric mean 1.01, n = 10). Reported page weight versus Chrome's true byte count: GitHub 99%, Wikipedia 94%, BBC 65%, The Guardian 27% disclosed (the rest are hidden cross-origin requests that the API prices at a typical size). One Wikipedia load reported almost no bytes (~0.01 MB) and a 0.9 s load, cause not found.

6. **Data limits**: one machine, simulated networks, one repeat per combination, failed loads dropped (mostly on Slow 3G, so the slowest pages are under-represented). Fast 4G error is mostly a few heavy, stalling pages (10% of loads cause half the error) plus day-to-day connection changes (see Latest results).
   **Connection-day check:** two of three held-out collection days (2026-10-21, 2026-11-04) were 3-4x slower than training. Before
   trusting any new collection, load a few training sites unthrottled and compare with their training times (median ratio near 1.0).
7. `predict` for wikipedia.org returned 1.25 s, far below the model's typical error scale; sanity-check profiles with very few bytes (the API warns for pages under 250 KB).
8. **Clean final test still missing.** Held-out-1 is now training data and held-out-2 was a slow day. Collect fresh unseen sites on a
   normal day, use them for nothing else, and score v6 and v7 on them.
9. **Test the frozen day-factor rule on a new day** (`HANDOFF.md` section 11.6): ~60 new sites on No_Throttle and Fast 4G, then
   `python evaluate_day_factor.py --day "<date>=collected/heldout3/runs.csv"`. The same collection can serve as the clean final test (item 8).
   If it holds, add the factor to the API (load 5 reference sites when the network changes, cache f).

## 10. Repo hygiene

Git-ignored: `__pycache__/`, `.venv/`, logs (`collected/*_log*.txt`), `collected/live_runs.jsonl`, `collected/os_*.csv`, `agent_state.json`, `network_requests.csv`, Rust build output (`target/`), Chrome's `_metadata/`, and API keys (`llm_strategy_extension/.env`).

The raw sitespeed.io output (`extension_rust/sitespeed/results/` and `failed_attempt*/`, about 3.6 GB) is also ignored because it is too
large for GitHub. The per-run and per-site tables made from it (`runs.csv`, `per_site_medians.csv`, `comparison.csv`) are committed.
`analyze.py` reads the raw folder, so it only works where that folder exists.

`collected/runs.csv` is the main dataset: commit it, and merge by appending if several people collect (the collector keys rows on url + network + cpu + cache + variant + repeat, so give each machine a different `--out` file and concatenate).
