"""Fit/evaluate a contextual bandit that selects the lowest-Speed-Index arm."""
from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
ARMS = ("browser_order", "critical_first", "visual_first")
FEATURES = ["context_total_bytes", "context_script_bytes", "context_requests", "context_image_share"]
NETWORKS = ["No_Throttle", "Fast_4G", "Slow_3G"]


def domain(raw: str) -> str:
    from urllib.parse import urlparse
    return (urlparse(raw).hostname or "").lower()


def load_trials(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path)
    d = d[(d.navigation_status == "success") & d.speed_index_ms_approx.notna()].copy()
    d["domain"] = d.url.map(domain)
    for name in FEATURES:
        d[name] = pd.to_numeric(d[name], errors="coerce")
    d = d.dropna(subset=FEATURES)
    complete = d.groupby("domain").arm.agg(lambda arms: set(arms) == set(ARMS))
    if complete.sum() < 5:
        raise SystemExit(f"Need at least five sites with valid SI for all arms; got {int(complete.sum())}.")
    return d


def raw_context(d: pd.DataFrame) -> np.ndarray:
    numeric = np.log1p(d[FEATURES[:3]].clip(lower=0).astype(float).values)
    numeric = np.column_stack([numeric, d[FEATURES[3]].clip(0, 1).astype(float).values])
    network = np.column_stack([(d.context_network_profile.astype(str).values == net).astype(float) for net in NETWORKS])
    return np.column_stack([numeric, network])


def split_domains(d: pd.DataFrame, seed: int):
    complete = d.groupby("domain").arm.agg(lambda arms: set(arms) == set(ARMS))
    unique = complete[complete].index.to_numpy()
    rng = np.random.default_rng(seed)
    rng.shuffle(unique)
    n_test = max(2, round(len(unique) * 0.20))
    test_domains = set(unique[:n_test])
    remaining = d[~d.domain.isin(test_domains)]
    if remaining.domain.nunique() < 3:
        raise SystemExit("Need at least three non-test domains with valid screenshot SI for training/validation.")
    n_val = max(1, round(remaining.domain.nunique() * 0.20))
    splitter = GroupShuffleSplit(n_splits=1, test_size=n_val / remaining.domain.nunique(), random_state=seed)
    tr, va = next(splitter.split(remaining, groups=remaining.domain))
    train = remaining.iloc[tr].copy()
    validation = remaining.iloc[va].copy()
    test = d[d.domain.isin(test_domains)].copy()
    return train, validation, test


class LinearContextualBandit:
    """Per-arm linear reward models, updated with full-feedback trial rewards."""

    def __init__(self, arm_count: int, feature_count: int, alpha: float, seed: int):
        self.weights = np.zeros((arm_count, feature_count + 1), dtype=float)
        self.alpha = alpha
        self.rng = random.Random(seed)

    def estimate(self, x: np.ndarray, arm: int) -> float:
        return float(self.weights[arm] @ np.append(x, 1.0))

    def update(self, x: np.ndarray, arm: int, reward: float) -> float:
        vector = np.append(x, 1.0)
        error = reward - float(self.weights[arm] @ vector)
        self.weights[arm] += self.alpha * error * vector
        return error * error

    def choose(self, x: np.ndarray) -> int:
        values = [self.estimate(x, a) for a in range(len(ARMS))]
        best = max(values)
        return self.rng.choice([a for a, value in enumerate(values) if np.isclose(value, best)])


def reward_from_si(si_ms: np.ndarray) -> np.ndarray:
    # SI is a cost: negate it so the bandit maximizes reward by minimizing SI.
    return -si_ms / 1000.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=Path, default=HERE / "trials.csv")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--alpha", type=float, default=0.004)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()

    data = load_trials(args.trials)
    train, validation, test = split_domains(data, args.seed)
    scaler = StandardScaler().fit(raw_context(train))
    X_train, X_val, X_test = (scaler.transform(raw_context(part)) for part in (train, validation, test))
    arm_ids = {name: i for i, name in enumerate(ARMS)}
    train_arm = train.arm.map(arm_ids).to_numpy()
    val_arm = validation.arm.map(arm_ids).to_numpy()
    test_arm = test.arm.map(arm_ids).to_numpy()
    train_reward = reward_from_si(train.speed_index_ms_approx.to_numpy(dtype=float))
    val_reward = reward_from_si(validation.speed_index_ms_approx.to_numpy(dtype=float))
    test_si = test.speed_index_ms_approx.to_numpy(dtype=float)

    bandit = LinearContextualBandit(len(ARMS), X_train.shape[1], args.alpha, args.seed)
    rng = np.random.default_rng(args.seed)
    loss_rows = []
    best_val_loss = float("inf")
    best_weights = None
    for epoch in range(1, args.epochs + 1):
        order = rng.permutation(len(train))
        td_losses = [bandit.update(X_train[i], int(train_arm[i]), float(train_reward[i])) for i in order]
        train_pred = np.asarray([bandit.estimate(x, a) for x, a in zip(X_train, train_arm)])
        val_pred = np.asarray([bandit.estimate(x, a) for x, a in zip(X_val, val_arm)])
        train_loss = float(np.mean((train_pred - train_reward) ** 2))
        val_loss = float(np.mean((val_pred - val_reward) ** 2))
        loss_rows.append({"epoch": epoch, "mean_squared_update_error": float(np.mean(td_losses)),
                          "train_reward_mse": train_loss, "validation_reward_mse": val_loss})
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            best_weights = bandit.weights.copy()
    bandit.weights = best_weights

    chosen_domains, selected_arms, selected_si = [], [], []
    for domain_name, rows in test.groupby("domain", sort=True):
        row = rows.iloc[0]
        raw = pd.DataFrame([row]).reset_index(drop=True)
        x = scaler.transform(raw_context(raw))[0]
        arm = bandit.choose(x)
        measured = float(rows.loc[rows.arm == ARMS[arm], "speed_index_ms_approx"].iloc[0])
        chosen_domains.append(domain_name)
        selected_arms.append(ARMS[arm])
        selected_si.append(measured)
    selected_df = pd.DataFrame({"domain": chosen_domains, "bandit_chosen_arm": selected_arms,
                                "bandit_chosen_si_ms_approx": selected_si})
    test = test.merge(selected_df, on="domain", how="left")

    scores = {}
    for arm in ARMS:
        vals = test.loc[test.arm == arm, "speed_index_ms_approx"].astype(float).to_numpy()
        scores[arm] = {"n": int(len(vals)), "mean_si_ms_approx": round(float(np.mean(vals)), 2) if len(vals) else None,
                       "median_si_ms_approx": round(float(np.median(vals)), 2) if len(vals) else None}
    actual_chosen = selected_df.bandit_chosen_si_ms_approx.to_numpy(dtype=float)
    default_si = test.loc[test.arm == "browser_order"].speed_index_ms_approx.astype(float).to_numpy()
    default_by_domain = test[test.arm == "browser_order"].drop_duplicates("domain").sort_values("domain")
    if len(default_by_domain) == len(actual_chosen):
        default_si = default_by_domain.speed_index_ms_approx.astype(float).to_numpy()
        improvement = (1 - float(np.mean(actual_chosen)) / max(float(np.mean(default_si)), 1e-9)) * 100
    else:
        improvement = None
    scores["bandit_policy_on_test_sites"] = {
        "n_sites": int(test.domain.nunique()), "mean_selected_si_ms_approx": round(float(np.mean(actual_chosen)), 2),
        "median_selected_si_ms_approx": round(float(np.median(actual_chosen)), 2),
        "mean_si_reduction_vs_browser_order_pct": round(improvement, 2) if improvement is not None else None,
        "note": "Offline counterfactual selection: all arms were measured on each test site; this is not a live bandit rollout."}

    test.to_csv(HERE / "heldout_trials_with_policy.csv", index=False)
    with (HERE / "loss_per_epoch.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=loss_rows[0].keys())
        writer.writeheader()
        writer.writerows(loss_rows)
    metrics = {"objective": "minimize screenshot-based Speed Index approximation (lower is better)",
               "metric_definition": "10-fps viewport screenshots; mean pixel distance from final screenshot integrated over time; not official WebPageTest SI",
               "training_domains": sorted(train.domain.unique().tolist()),
               "validation_domains": sorted(validation.domain.unique().tolist()),
               "test_domains": sorted(test.domain.unique().tolist()),
               "training_trials": int(len(train)), "validation_trials": int(len(validation)),
               "test_trials": int(len(test)), "epochs": args.epochs, "alpha": args.alpha,
               "arms": list(ARMS), "heldout_scores": scores,
               "warning": "A contextual bandit applied to web prioritization is not by itself novel. This is a client-side request-gating prototype, not server-side HTTP/3 reprioritization."
               }
    (HERE / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    report_lines = [
        "# Contextual Bandit for Screenshot-Based Page Speed Index",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Objective",
        "",
        "Minimize Speed Index (SI). Lower SI means that visible content became complete earlier; the agent reward is negative SI in seconds.",
        "",
        "## Method",
        "",
        f"We collected {len(data)} valid screenshot-SI trials across {data.domain.nunique()} public sites. Each site was visited under all three request-order arms with randomized order. Partial sites contribute observed arm rewards to training/validation; held-out test sites require all three arms. The split used {train.domain.nunique()} training, {validation.domain.nunique()} validation, and {test.domain.nunique()} held-out test sites.",
        "",
        "A linear contextual bandit predicts reward separately for each arm from historical ALO page-size, request-count, image-share, and network-profile context. It was trained for 30 epochs. The test policy chooses the arm with the highest predicted reward.",
        "",
        "## Held-out outcomes",
        "",
        "SI values below are screenshot-based approximations; lower is better.",
        "",
        "| Policy | Test trials | Mean SI approximation (ms) | Median SI approximation (ms) |",
        "|---|---:|---:|---:|",
    ]
    for arm in ARMS:
        score = scores[arm]
        report_lines.append(f"| {arm} | {score['n']} | {score['mean_si_ms_approx'] if score['mean_si_ms_approx'] is not None else '—'} | {score['median_si_ms_approx'] if score['median_si_ms_approx'] is not None else '—'} |")
    policy_score = scores["bandit_policy_on_test_sites"]
    report_lines += [
        f"| Bandit-selected per site | {policy_score['n_sites']} | {policy_score['mean_selected_si_ms_approx']} | {policy_score['median_selected_si_ms_approx']} |",
        "",
        f"Descriptive SI reduction of the bandit-selected arm versus browser order: {policy_score['mean_si_reduction_vs_browser_order_pct']}%.",
        "",
        "## Interpretation and limits",
        "",
        "The number of held-out sites is small, so these results are descriptive and do not establish statistical significance. The SI implementation compares downscaled viewport screenshots to the final screenshot at 10 frames per second. It is not the official WebPageTest SpeedIndex. Request gating changes client-side dispatch; it does not alter server-side HTTP/3 priority frames. All arms were measured for every site, so training uses full feedback rather than a live online-bandit deployment.",
        "",
        "Replacing DQN with a contextual bandit alone is not novelty. A candidate contribution is a lightweight client-side policy evaluated on real visual outcomes and held-out site contexts; a literature review is still required before claiming novelty.",
        "",
        "## Position against prior work",
        "",
        "xPrio already applies DQN to runtime browser/transport signals and adapts HTTP/3 urgency/incremental priorities. VGPrio already learns website-specific schedules against visual SpeedIndex. This prototype differs at the experiment boundary: it uses client-side request-dispatch gating and historical ALO workload context. Its results do not reproduce or directly compete with origin-side HTTP/3 scheduling.",
        "",
        "## References",
        "",
        "- Sander et al., [xPrio: Crosslayer Web Resource Prioritization at Runtime](https://doi.org/10.1145/3808675), 2026.",
        "- Sander et al., [VGPrio: Visually Guided HTTP/3 Prioritization](https://www.comsys.rwth-aachen.de/publication/2025/2025_sander_vgprio/), 2025.",
        "- [WebPageTest Speed Index documentation](https://github.com/catchpoint/WebPageTest.docs/blob/main/src/metrics/SpeedIndex.md).",
    ]
    (HERE / "research_report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    model = {"algorithm": "linear contextual bandit; full-feedback offline training",
             "arms": list(ARMS), "features": FEATURES + [f"network_{n}" for n in NETWORKS],
             "scaler_mean": scaler.mean_.tolist(), "scaler_scale": scaler.scale_.tolist(),
             "reward": "negative screenshot-based SI approximation in seconds",
             "weights": bandit.weights.tolist(), "epochs": args.epochs, "alpha": args.alpha,
             "trained_at_utc": datetime.now(timezone.utc).isoformat(), "metrics": metrics}
    (HERE / "model.json").write_text(json.dumps(model, indent=2), encoding="utf-8")

    plt.figure(figsize=(8, 5))
    plt.plot([r["epoch"] for r in loss_rows], [r["train_reward_mse"] for r in loss_rows], label="Train reward MSE")
    plt.plot([r["epoch"] for r in loss_rows], [r["validation_reward_mse"] for r in loss_rows], label="Validation reward MSE")
    plt.xlabel("Epoch")
    plt.ylabel("Reward prediction MSE")
    plt.title("Contextual bandit training loss")
    plt.grid(alpha=0.25)
    plt.legend()
    plt.tight_layout()
    plt.savefig(HERE / "loss_curve.png", dpi=160)
    plt.close()
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
