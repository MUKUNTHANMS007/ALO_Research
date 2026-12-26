# Contextual bandit for visual page loading

This experiment replaces the earlier load-time prediction target with a visual loading objective. The contextual bandit selects one client-side request-order policy per page using historical page/network features. Its reward is negative screenshot-based Speed Index, so **lower Speed Index means higher reward**.

## Run

From `ALO_Research`:

```powershell
.\.venv\Scripts\python.exe contextual_bandit/collect.py --count 20
.\.venv\Scripts\python.exe contextual_bandit/train.py --epochs 30
```

The collector takes unique domains from `page_runs_clean.csv`, visits each in Chrome, randomizes policy-arm order, and measures every arm on every site. It records `trials.csv`, `websites.txt`, request and page metrics, and an approximate visual SI from 10-fps viewport screenshots.

Arms:

- `browser_order`: browser request order, passed through the same short-batch route gate as the treatments.
- `critical_first`: favor stylesheets and scripts before images and other resources.
- `visual_first`: favor render blockers, then images detected in the initial viewport.

The trainer splits by domain into train, validation, and held-out test sets; partial site runs contribute observed arm rewards to training/validation, while held-out test sites must have all three arms. It fits a per-arm linear reward model for 30 epochs, selects the lowest predicted-SI arm on held-out site contexts, and saves `model.json`, `loss_per_epoch.csv`, `loss_curve.png`, `metrics.json`, `heldout_trials_with_policy.csv`, and `research_report.md`.

Choose an arm for a page profile with `predict.py`; for example:

```powershell
.\.venv\Scripts\python.exe contextual_bandit/predict.py --total-bytes 800000 --script-bytes 500000 --requests 50 --image-share 0.15 --network-profile No_Throttle
```

## Measurement and research limits

The screenshot SI is a transparent pixel-difference approximation integrated over time. It is **not the official WebPageTest Speed Index** and should be described as `SI approximation` in results. A publishable follow-up should use video-based SpeedIndex tooling and repeated paired runs.

The arms gate client-side request dispatch. They do not rewrite HTTP/3 `Priority` signals at the origin, and the results cannot establish that server-side HTTP/3 scheduling improved. Request interception adds a small common delay to all arms. The bandit is trained with full feedback because all three arms are measured per site; this is an offline contextual-bandit comparison, not a deployed online bandit.

Simply replacing DQN with a contextual bandit is not a novelty claim. A defensible candidate contribution is a low-overhead, browser-side policy evaluated against real visual outcomes and client-visible site/network context. The literature review must verify what is genuinely new before making a “first” claim.
