#!/bin/bash
# 1) Slow 3G for the first held-out set (appends to the existing rerun file; resumable)
# 2) second, larger held-out set on all three networks
cd "$(dirname "$0")"
A="--variants baseline --cpus cpu_1x --caches cold --repeats 1 --keep-awake"
python collect.py --urls heldout_urls.txt $A --networks Slow_3G --out collected/heldout_rerun/runs.csv >> collected/heldout_rerun_log.txt 2>&1
python collect.py --urls heldout2_urls.txt $A --out collected/heldout2/runs.csv >> collected/heldout2_log.txt 2>&1
