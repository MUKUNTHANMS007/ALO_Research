"""Synthetic contextual-policy benchmark for ALO.

The trained sequential Q-learning model is in train_rl.py. This file remains a
synthetic comparison benchmark; neither file implements a live HTTP/3 server.
"""
from __future__ import annotations

import argparse
import csv
import random
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "results.csv"


@dataclass(frozen=True)
class Context:
    network: str
    device: str
    rtt_ms: int
    kbps: int
    cpu_ms_per_kb: float


CONTEXTS = {
    "wifi_pc": Context("wifi", "pc", 20, 25000, 0.025),
    "mobile_4g": Context("4g", "mobile", 70, 9000, 0.11),
    "mobile_slow": Context("slow", "mobile", 350, 450, 0.20),
}
KINDS = ("html", "css", "script", "image", "font")


@dataclass
class Resource:
    kind: str
    size_kb: int
    critical: bool
    dependency: int


def make_page(rng: random.Random) -> list[Resource]:
    page = [Resource("html", rng.randint(20, 80), True, 0)]
    for kind, count in (("css", rng.randint(2, 5)), ("script", rng.randint(3, 8)),
                        ("font", rng.randint(1, 3)), ("image", rng.randint(8, 20))):
        for i in range(count):
            size = {"css": rng.randint(5, 45), "script": rng.randint(10, 120),
                    "font": rng.randint(15, 90), "image": rng.randint(20, 500)}[kind]
            critical = kind == "css" or (kind == "script" and i < 2)
            page.append(Resource(kind, size, critical, rng.randint(0, 2)))
    return page


# Five scheduling actions represent different resource prioritization strategies.
TEMPLATES = {
    "round_robin": lambda r: (0, 0, 0, 0),
    "render_blocking": lambda r: (0 if r.kind == "css" else 1 if r.kind == "script" and r.critical else 2 if r.kind == "html" else 3 if r.kind == "font" else 4, r.size_kb, r.dependency, 0),
    "small_first": lambda r: (0, r.size_kb, 0, 0),
    "dependency_first": lambda r: (0, r.dependency, 0 if r.critical else 1, r.size_kb),
    "critical_then_small": lambda r: (0 if r.critical else 1, r.size_kb, r.dependency, 0),
}


def schedule(page: list[Resource], context: Context, action: str) -> tuple[float, float]:
    """Approximate completion times; RR shares link capacity, policies order responses."""
    if action == "round_robin":
        remaining = {i: float(resource.size_kb) for i, resource in enumerate(page)}
        network_finish: dict[int, float] = {}
        now = float(context.rtt_ms)
        active = set(remaining)
        rate_per_ms = context.kbps / 8000  # KB/ms, shared equally among active responses
        while active:
            per_stream_rate = rate_per_ms / len(active)
            step = min(remaining[i] / per_stream_rate for i in active)
            now += step
            done = [i for i in active if remaining[i] <= per_stream_rate * step + 1e-9]
            for i in active:
                remaining[i] = max(0.0, remaining[i] - per_stream_rate * step)
            for i in done:
                network_finish[i] = now
                active.remove(i)
        finishes = []
        for i, resource in enumerate(page):
            render = resource.size_kb * context.cpu_ms_per_kb if resource.kind in {"css", "script", "font"} else 0
            finishes.append((resource, network_finish[i] + render))
        critical = [finish for resource, finish in finishes if resource.critical]
        return max(critical, default=0), max((finish for _, finish in finishes), default=0)

    ordered = sorted(page, key=TEMPLATES[action])
    now = float(context.rtt_ms)
    finishes: list[tuple[Resource, float]] = []
    for resource in ordered:
        download = resource.size_kb * 8 * 1000 / context.kbps
        render = resource.size_kb * context.cpu_ms_per_kb if resource.kind in {"css", "script", "font"} else 0
        now += download + render
        finishes.append((resource, now))
    critical = [finish for resource, finish in finishes if resource.critical]
    return max(critical, default=0), max((finish for _, finish in finishes), default=0)


class ContextualQLearner:
    """Tabular contextual bandit: choose a priority template for network/device."""

    def __init__(self, actions: list[str], alpha: float = 0.15, epsilon: float = 0.12):
        self.actions = actions
        self.alpha = alpha
        self.epsilon = epsilon
        self.q: dict[tuple[tuple[str, ...], str], float] = {}

    def choose(self, key: tuple[str, str], rng: random.Random, explore: bool) -> str:
        if explore and rng.random() < self.epsilon:
            return rng.choice(self.actions)
        return max(self.actions, key=lambda action: self.q.get((key, action), 0.0))

    def update(self, key: tuple[str, str], action: str, reward: float) -> None:
        old = self.q.get((key, action), 0.0)
        self.q[(key, action)] = old + self.alpha * (reward - old)


def run(seed: int, training_episodes: int, evaluation_episodes: int) -> list[dict[str, object]]:
    rng = random.Random(seed)
    actions = list(TEMPLATES)
    agent = ContextualQLearner(actions)
    for episode in range(training_episodes):
        for context in CONTEXTS.values():
            for _ in range(4):
                page = make_page(rng)
                action = agent.choose((context.network, context.device), rng, explore=True)
                fcp, plt = schedule(page, context, action)
                # Reward both early rendering and completion; scale to keep values stable.
                agent.update((context.network, context.device), action, -(0.65 * fcp + 0.35 * plt) / 1000)

    rows = []
    for name, context in CONTEXTS.items():
        totals = {"round_robin": [0.0, 0.0], "drp_rl": [0.0, 0.0]}
        selected: dict[str, int] = {}
        for _ in range(evaluation_episodes):
            page = make_page(rng)
            learned = agent.choose((context.network, context.device), rng, explore=False)
            selected[learned] = selected.get(learned, 0) + 1
            for label, action in (("round_robin", "round_robin"), ("drp_rl", learned)):
                fcp, plt = schedule(page, context, action)
                totals[label][0] += fcp
                totals[label][1] += plt
        for condition, (fcp_sum, plt_sum) in totals.items():
            rows.append({
                "context": name, "network": context.network, "device": context.device,
                "condition": condition, "episodes": evaluation_episodes,
                "mean_fcp_ms": round(fcp_sum / evaluation_episodes, 2),
                "mean_plt_ms": round(plt_sum / evaluation_episodes, 2),
                "selected_policy": max(selected, key=selected.get) if condition == "drp_rl" else "round_robin",
                "policy_counts": ";".join(f"{k}:{v}" for k, v in sorted(selected.items())) if condition == "drp_rl" else "",
            })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261208)
    parser.add_argument("--training-episodes", type=int, default=400)
    parser.add_argument("--evaluation-episodes", type=int, default=100)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    rows = run(args.seed, args.training_episodes, args.evaluation_episodes)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {args.output}")
    for row in rows:
        if row["condition"] == "drp_rl":
            base = next(r for r in rows if r["context"] == row["context"] and r["condition"] == "round_robin")
            fcp_gain = (1 - float(row["mean_fcp_ms"]) / float(base["mean_fcp_ms"])) * 100
            plt_gain = (1 - float(row["mean_plt_ms"]) / float(base["mean_plt_ms"])) * 100
            print(f"{row['context']}: policy={row['selected_policy']}, FCP change={fcp_gain:+.1f}%, PLT change={plt_gain:+.1f}%")


if __name__ == "__main__":
    main()
