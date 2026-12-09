# ALO dynamic resource prioritization experiment

This experiment includes real-site browser collection and an episodic Q-learning resource scheduler trained from those captures. Scheduling rewards and policy comparisons are simulated, not measured against the public sites' servers.

## Visit real websites

From `ALO_Research`, with dependencies installed in `.venv`:

```powershell
.\.venv\Scripts\python.exe experiments/http3_drp/collect_real.py --limit 10
```

It visits the first 10 sites in `test_urls.txt` in a fresh browser context per site. `real_pages.csv` records observed FCP/LCP/load time, request/byte totals, resource-type totals, and connection setup timing. `real_resources.csv` records each request's resource type, transferred bytes, failure status, and whether it came from a third-party host. These files append on later runs. Set `--limit 30` to visit the full comparison list, or pass `--urls path.txt` to use another list. Failed and timed-out pages are retained with their status.

Train Q-learning from captured real-site resource features and evaluate on held-out websites:

```powershell
.\.venv\Scripts\python.exe experiments/http3_drp/train_rl.py
```

The Q-learning state includes device/network buckets, remaining critical and noncritical resource counts/bytes, image share, and available resource classes. Each action chooses the next resource class; rewards use simulated FCP/PLT cost. The default run trains for 1,000 episodes and saves the Q-table and training metadata to `rl_model.json`; held-out comparisons go to `rl_results.csv`. It uses `real_pages.csv` and `real_resources.csv` from the collector. `replay_real.py` remains as a compatibility entry point to this trainer.

The synthetic-only simulator can still be run with:

Run from `ALO_Research`:

```powershell
python experiments/http3_drp/simulate.py
```

The deterministic default run trains on generated page workloads, evaluates on fresh generated workloads, prints per-context percentage changes, and writes `experiments/http3_drp/results.csv`. Change the seed or episode counts with `--seed`, `--training-episodes`, and `--evaluation-episodes`.

## Scope and limits

The RL model trains on real browser-captured resource features and holds out entire sites. The transition and reward model is simulated; public sites did not run with ALO-controlled priorities. In the current two-site held-out simulation, Q-learning trails the critical-first heuristic slightly, so it has not demonstrated an advantage yet. These comparisons are offline simulations, not measured browser speedups or reproductions of the paper's reported gains. A real policy evaluation needs a controlled HTTP/3 origin that can vary server scheduling and replay the same workload under each policy.

To evaluate real HTTP/3 stream scheduling, ALO would need a controlled origin server using a QUIC/HTTP/3 stack, a browser/client workload, TLS certificates, and network/device test profiles. The Chrome extension cannot reprioritize resources on third-party origins such as Stack Overflow; only the server operator can change how that origin schedules responses.
