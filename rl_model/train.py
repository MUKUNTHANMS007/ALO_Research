"""Train a contextual-bandit RL load-time predictor and compare regressors.

Each row is a one-step episode: observe ALO page features, choose a load-time
bin, receive negative squared log-time error, then update that action's Q model.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import (mean_absolute_error, mean_squared_error, median_absolute_error,
                             r2_score)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, GridSearchCV
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeRegressor

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
HISTORY_CSV = PROJECT / "page_runs_clean.csv"
LIVE_CSV = HERE / "live_sites.csv"
FEATURES = ["total_network_bytes", "script_bytes", "request_count", "image_bytes"]
NETWORKS = ["Fast_4G", "No_Throttle", "Slow_3G"]
ET_FEATURES = FEATURES  # intersection with page_runs_clean; its 3rd-party feature is host count, not request count
DT_FEATURES = ["total_network_bytes"]


def domain(raw: str) -> str:
    return (urlparse(raw if "://" in raw else "https://" + raw).hostname or "").lower()


def read_live(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path)
    d = d[(d.navigation_status == "success") & d.page_load_time_ms.notna() & (d.page_load_time_ms > 100)].copy()
    if "third_party_request_count" not in d:
        d["third_party_request_count"] = 0
    d["url_domain"] = d.url.map(domain)
    return d


def read_history(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path)
    d = d[d.page_load_time_ms.notna() & (d.page_load_time_ms > 100)].copy()
    d["url_domain"] = d.url.map(domain)
    return d


def transform(d: pd.DataFrame) -> np.ndarray:
    base = np.log1p(d[FEATURES].fillna(0).clip(lower=0).astype(float).values)
    network = np.column_stack([(d.network_profile.astype(str).values == name).astype(float) for name in NETWORKS])
    return np.column_stack([base, network])


FEATURE_NAMES = [f"log1p_{name}" for name in FEATURES] + [f"network_{name}" for name in NETWORKS]


class ContextualBanditRegressor:
    """Linear Q(s,a) model; each action is a candidate log-load-time quantile."""

    def __init__(self, centers: np.ndarray, alpha: float, epsilon: float, seed: int):
        self.centers = centers
        self.alpha = alpha
        self.epsilon = epsilon
        self.rng = random.Random(seed)
        self.weights = np.zeros((len(centers), 8), dtype=float)  # 7 inputs plus bias

    def q_values(self, x: np.ndarray) -> np.ndarray:
        return self.weights @ np.append(x, 1.0)

    def choose(self, x: np.ndarray, explore: bool) -> int:
        if explore and self.rng.random() < self.epsilon:
            return self.rng.randrange(len(self.centers))
        q = self.q_values(x)
        best = np.flatnonzero(np.isclose(q, q.max(), rtol=1e-10, atol=1e-12))
        return int(self.rng.choice(best.tolist()))

    def update(self, x: np.ndarray, action: int, actual_log_ms: float) -> float:
        vector = np.append(x, 1.0)
        reward = -float((self.centers[action] - actual_log_ms) ** 2)
        error = reward - float(self.weights[action] @ vector)
        self.weights[action] += self.alpha * error * vector
        return error * error

    def predict_log(self, X: np.ndarray) -> np.ndarray:
        # Greedy prediction at inference; no exploration.
        return np.asarray([self.centers[int(np.argmax(self.q_values(x)))] for x in X])


def metric_dict(actual_ms: np.ndarray, predicted_ms: np.ndarray) -> dict:
    eps = 1e-9
    return {"n": int(len(actual_ms)), "mae_ms": round(float(mean_absolute_error(actual_ms, predicted_ms)), 2),
            "median_absolute_error_ms": round(float(median_absolute_error(actual_ms, predicted_ms)), 2),
            "rmse_ms": round(float(math.sqrt(mean_squared_error(actual_ms, predicted_ms))), 2),
            "r2": round(float(r2_score(actual_ms, predicted_ms)), 4) if len(actual_ms) > 1 else None,
            "mape_pct": round(float(np.mean(np.abs(actual_ms - predicted_ms) / np.maximum(actual_ms, eps)) * 100), 2)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=HISTORY_CSV)
    parser.add_argument("--live", type=Path, default=LIVE_CSV)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--actions", type=int, default=15, help="number of load-time bins/actions")
    parser.add_argument("--alpha", type=float, default=0.002)
    parser.add_argument("--epsilon", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()

    history = read_history(args.history)
    live = read_live(args.live)
    if len(live) < 2:
        raise SystemExit(f"Need at least 2 successful fresh visits with load times; found {len(live)}. Run collect_sites.py first.")
    live_hosts = set(live.url_domain)
    development = history[~history.url_domain.isin(live_hosts)].copy()
    if development.url_domain.nunique() < 5:
        raise SystemExit("Too few training domains remain after holding out the fresh websites.")

    # Split by hostname: rows from one website never appear in both training and validation.
    split = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=args.seed)
    tr_idx, va_idx = next(split.split(development, groups=development.url_domain))
    train, valid = development.iloc[tr_idx].copy(), development.iloc[va_idx].copy()
    y_train = np.log1p(train.page_load_time_ms.astype(float).values)
    y_valid = np.log1p(valid.page_load_time_ms.astype(float).values)
    scaler = StandardScaler().fit(transform(train))
    X_train, X_valid, X_live = scaler.transform(transform(train)), scaler.transform(transform(valid)), scaler.transform(transform(live))
    centers = np.unique(np.quantile(y_train, np.linspace(0.02, 0.98, args.actions)))
    if len(centers) < 2:
        raise SystemExit("Training targets do not contain enough distinct load times for RL actions.")

    agent = ContextualBanditRegressor(centers, args.alpha, args.epsilon, args.seed)
    rng = np.random.default_rng(args.seed)
    history_rows = []
    for epoch in range(1, args.epochs + 1):
        order = rng.permutation(len(y_train))
        td_losses = []
        for idx in order:
            x, y = X_train[idx], y_train[idx]
            action = agent.choose(x, explore=True)
            td_losses.append(agent.update(x, action, y))
        # Regression loss is measured using greedy predictions, without exploration.
        tr_pred = agent.predict_log(X_train)
        va_pred = agent.predict_log(X_valid)
        history_rows.append({"epoch": epoch, "mean_td_loss": float(np.mean(td_losses)),
                             "train_mse_log": float(np.mean((tr_pred - y_train) ** 2)),
                             "validation_mse_log": float(np.mean((va_pred - y_valid) ** 2)),
                             "epsilon": max(0.03, args.epsilon * (1 - epoch / (args.epochs + 1)))})
        agent.epsilon = history_rows[-1]["epsilon"]

    # Final metrics use only new live visits from domains excluded from all training.
    live_actual = live.page_load_time_ms.astype(float).values
    rl_log_pred = agent.predict_log(X_live)
    rl_pred = np.maximum(0, np.expm1(rl_log_pred))

    # Comparable baselines use the feature sets documented in train_model.py / train_tree.py.
    # The clean historical CSV has third_party_hosts, not third_party_request_count, so use the
    # shared four-feature Extra Trees input instead of silently treating those as equivalent.
    et = ExtraTreesRegressor(n_estimators=300, min_samples_leaf=2, max_features=0.6, random_state=0, n_jobs=1)
    et.fit(X_train, y_train)
    et_pred = np.maximum(0, np.expm1(et.predict(X_live)))
    dt_X_train = np.column_stack([np.log1p(train.total_network_bytes.astype(float).values),
                                  (train.network_profile.values[:, None] == np.asarray(NETWORKS)[None, :]).astype(float)])
    dt_X_live = np.column_stack([np.log1p(live.total_network_bytes.astype(float).values),
                                 (live.network_profile.values[:, None] == np.asarray(NETWORKS)[None, :]).astype(float)])
    dt_grid = GridSearchCV(DecisionTreeRegressor(random_state=0),
                           {"max_depth": [3, 4, 5, 6], "min_samples_leaf": [5, 10, 20]},
                           cv=GroupKFold(3), scoring="r2", n_jobs=1)
    # Train the readable tree on total bytes + network one-hot inputs, like the project tree.
    dt_grid.fit(dt_X_train, y_train, groups=train.url_domain.values)
    dt = DecisionTreeRegressor(random_state=0, **dt_grid.best_params_).fit(dt_X_train, y_train)
    dt_pred = np.maximum(0, np.expm1(dt.predict(dt_X_live)))

    metrics = {"target": "page_load_time_ms", "live_test_domains": sorted(live_hosts),
               "historical_training_domains": sorted(set(train.url_domain)),
               "historical_validation_domains": sorted(set(valid.url_domain)),
               "training_rows": int(len(train)), "validation_rows": int(len(valid)), "live_test_rows": int(len(live)),
               "epochs": args.epochs, "features": FEATURE_NAMES,
               "rl": metric_dict(live_actual, rl_pred), "extra_trees_shared_features": metric_dict(live_actual, et_pred),
               "decision_tree_total_bytes_network": metric_dict(live_actual, dt_pred),
               "note": "Fresh real-site test visits are domain-held-out. RL rewards are negative squared error in log load time."}
    (HERE / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    pred_rows = []
    for i, row in enumerate(live.itertuples(index=False)):
        pred_rows.append({"url": row.url, "actual_load_ms": live_actual[i], "rl_predicted_ms": rl_pred[i],
                          "extra_trees_predicted_ms": et_pred[i], "decision_tree_predicted_ms": dt_pred[i],
                          "absolute_error_ms": abs(live_actual[i] - rl_pred[i])})
    with (HERE / "predictions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=pred_rows[0].keys())
        writer.writeheader()
        writer.writerows(pred_rows)
    with (HERE / "loss_per_epoch.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=history_rows[0].keys())
        writer.writeheader()
        writer.writerows(history_rows)
    plt.figure(figsize=(8, 5))
    plt.plot([r["epoch"] for r in history_rows], [r["train_mse_log"] for r in history_rows], label="Train MSE (log ms)")
    plt.plot([r["epoch"] for r in history_rows], [r["validation_mse_log"] for r in history_rows], label="Validation MSE (log ms)")
    plt.xlabel("Epoch")
    plt.ylabel("Mean squared error")
    plt.title("RL load-time prediction loss")
    plt.grid(alpha=0.25)
    plt.legend()
    plt.tight_layout()
    plt.savefig(HERE / "loss_curve.png", dpi=160)
    plt.close()

    model_data = {"algorithm": "one-step contextual bandit (Q-learning reward model)",
                  "target": "log1p(page_load_time_ms)", "actions_log_ms": centers.tolist(),
                  "weights": agent.weights.tolist(), "feature_names": FEATURE_NAMES,
                  "scaler_mean": scaler.mean_.tolist(), "scaler_scale": scaler.scale_.tolist(),
                  "epochs": args.epochs, "alpha": args.alpha, "seed": args.seed,
                  "trained_at_utc": datetime.now(timezone.utc).isoformat(), "metrics": metrics}
    (HERE / "model.json").write_text(json.dumps(model_data, indent=2), encoding="utf-8")
    joblib.dump({"extra_trees": et, "decision_tree": dt, "decision_tree_grid_params": dt_grid.best_params_}, HERE / "baselines.joblib")
    print(f"RL load-time model trained for {args.epochs} epochs; fresh held-out sites n={len(live)}.")
    print(json.dumps(metrics, indent=2))
    print(f"Saved model, per-epoch losses, curve, metrics, and predictions under {HERE}")


if __name__ == "__main__":
    main()
