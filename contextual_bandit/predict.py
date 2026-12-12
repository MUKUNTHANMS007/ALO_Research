"""Choose a page-loading arm from historical ALO context features."""
import argparse
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
NETWORKS = ("No_Throttle", "Fast_4G", "Slow_3G")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=HERE / "model.json")
    parser.add_argument("--total-bytes", type=float, required=True)
    parser.add_argument("--script-bytes", type=float, required=True)
    parser.add_argument("--requests", type=float, required=True)
    parser.add_argument("--image-share", type=float, required=True)
    parser.add_argument("--network-profile", choices=NETWORKS, required=True)
    args = parser.parse_args()
    model = json.loads(args.model.read_text(encoding="utf-8"))
    x = np.asarray([np.log1p(max(args.total_bytes, 0)), np.log1p(max(args.script_bytes, 0)),
                    np.log1p(max(args.requests, 0)), min(1, max(0, args.image_share)),
                    *[float(args.network_profile == n) for n in NETWORKS]])
    x = (x - np.asarray(model["scaler_mean"])) / np.asarray(model["scaler_scale"])
    values = np.asarray(model["weights"]) @ np.append(x, 1.0)
    index = int(np.argmax(values))
    print(json.dumps({"selected_arm": model["arms"][index], "estimated_reward": round(float(values[index]), 5),
                      "reward_definition": model["reward"]}, indent=2))


if __name__ == "__main__":
    main()
