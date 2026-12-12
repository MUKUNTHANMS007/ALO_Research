# Contextual Bandit for Screenshot-Based Page Speed Index

Generated: 2026-12-09T07:40:24.973160+00:00

## Objective

Minimize Speed Index (SI). Lower SI means that visible content became complete earlier; the agent reward is negative SI in seconds.

## Method

We collected 35 valid screenshot-SI trials across 13 public sites. Each site was visited under all three request-order arms with randomized order. Partial sites contribute observed arm rewards to training/validation; held-out test sites require all three arms. The split used 9 training, 2 validation, and 2 held-out test sites.

A linear contextual bandit predicts reward separately for each arm from historical ALO page-size, request-count, image-share, and network-profile context. It was trained for 30 epochs. The test policy chooses the arm with the highest predicted reward.

## Held-out outcomes

SI values below are screenshot-based approximations; lower is better.

| Policy | Test trials | Mean SI approximation (ms) | Median SI approximation (ms) |
|---|---:|---:|---:|
| browser_order | 2 | 485.76 | 485.76 |
| critical_first | 2 | 2946.41 | 2946.41 |
| visual_first | 2 | 651.02 | 651.02 |
| Bandit-selected per site | 2 | 472.25 | 472.25 |

Descriptive SI reduction of the bandit-selected arm versus browser order: 2.78%.

## Interpretation and limits

The number of held-out sites is small, so these results are descriptive and do not establish statistical significance. The SI implementation compares downscaled viewport screenshots to the final screenshot at 10 frames per second. It is not the official WebPageTest SpeedIndex. Request gating changes client-side dispatch; it does not alter server-side HTTP/3 priority frames. All arms were measured for every site, so training uses full feedback rather than a live online-bandit deployment.

Replacing DQN with a contextual bandit alone is not novelty. A candidate contribution is a lightweight client-side policy evaluated on real visual outcomes and held-out site contexts; a literature review is still required before claiming novelty.

## Position against prior work

xPrio already applies DQN to runtime browser/transport signals and adapts HTTP/3 urgency/incremental priorities. VGPrio already learns website-specific schedules against visual SpeedIndex. This prototype differs at the experiment boundary: it uses client-side request-dispatch gating and historical ALO workload context. Its results do not reproduce or directly compete with origin-side HTTP/3 scheduling.

## References

- Sander et al., [xPrio: Crosslayer Web Resource Prioritization at Runtime](https://doi.org/10.1145/3808675), 2026.
- Sander et al., [VGPrio: Visually Guided HTTP/3 Prioritization](https://www.comsys.rwth-aachen.de/publication/2025/2025_sander_vgprio/), 2025.
- [WebPageTest Speed Index documentation](https://github.com/catchpoint/WebPageTest.docs/blob/main/src/metrics/SpeedIndex.md).
