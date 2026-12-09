# RL load-time prediction experiment

This folder contains the replacement load-time predictor. It predicts `page_load_time_ms` from the ALO page/network features instead of scheduling resources.

## Features and training data

The project Extra Trees predictor uses total bytes, script bytes, request count, image bytes, third-party request count, and network profile. `page_runs_clean.csv` has `third_party_hosts` (host count) rather than `third_party_request_count`, so this experiment uses the shared inputs: **total bytes, script bytes, request count, image bytes, and network profile**. This matches the common four page features used by Extra Trees plus the network one-hot features. The decision-tree baseline uses total bytes and network profile, matching the project’s readable tree.

The historical rows in `page_runs_clean.csv` train and validate the RL policy by hostname. Fresh public-site visits from 20 domains selected from that CSV are held out for final metrics. The training never uses those domains' historical rows, preventing same-site leakage into the fresh-site evaluation.

## Run

From `ALO_Research`:

```powershell
.\.venv\Scripts\python.exe rl_model/collect_sites.py --count 20
.\.venv\Scripts\python.exe rl_model/train.py --epochs 30
```

Predict from a page profile using the trained artifact:

```powershell
.\.venv\Scripts\python.exe rl_model/predict.py --total-bytes 800000 --script-bytes 500000 --request-count 50 --image-bytes 120000 --network-profile No_Throttle
```

The collector writes the chosen URLs to `websites.txt` and browser observations to `live_sites.csv`. The trainer saves:

- `model.json` — action values, feature scaler, training metadata, and final metrics.
- `loss_per_epoch.csv` and `loss_curve.png` — per-epoch TD loss and greedy train/validation MSE.
- `metrics.json` — MAE, median absolute error, RMSE, R², and MAPE for RL and baselines.
- `predictions.csv` — actual and predicted load time per fresh site.
- `baselines.joblib` — fitted Extra Trees and decision-tree comparison models.

The RL model is a one-step contextual bandit: each page's features are the state, a discrete load-time bin is the action, and negative squared log-time prediction error is the reward. This makes it an RL-style predictor, but not a sequential policy interacting with a live website. Its final scores are regression metrics, not classification accuracy.

The browser visits and labels are real. The 30 epochs learn from the project’s previously collected labeled page-load data. Fresh site visits are strictly held out for final evaluation. This is important because one fresh load per site cannot train a meaningful per-site model and evaluate it independently at the same time.
