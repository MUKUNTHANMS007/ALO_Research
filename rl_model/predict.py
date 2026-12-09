"""Use the trained contextual RL model for one page's observed ALO features."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=HERE / "model.json")
    parser.add_argument("--total-bytes", type=float, required=True)
    parser.add_argument("--script-bytes", type=float, required=True)
    parser.add_argument("--request-count", type=float, required=True)
    parser.add_argument("--image-bytes", type=float, required=True)
    parser.add_argument("--network-profile", choices=["Fast_4G", "No_Throttle", "Slow_3G"], required=True)
    args = parser.parse_args()

    model = json.loads(args.model.read_text(encoding="utf-8"))
    features = np.asarray([[np.log1p(max(0, args.total_bytes)), np.log1p(max(0, args.script_bytes)),
                            np.log1p(max(0, args.request_count)), np.log1p(max(0, args.image_bytes)),
                            *[float(args.network_profile == p) for p in ("Fast_4G", "No_Throttle", "Slow_3G")]]])
    scaled = (features - np.asarray(model["scaler_mean"])) / np.asarray(model["scaler_scale"])
    q_values = np.asarray(model["weights"]) @ np.append(scaled[0], 1.0)
    action = int(np.argmax(q_values))
    prediction_ms = max(0.0, float(np.expm1(model["actions_log_ms"][action])))
    print(json.dumps({"predicted_page_load_time_ms": round(prediction_ms, 2),
                      "network_profile": args.network_profile, "chosen_action_bin": action}, indent=2))


if __name__ == "__main__":
    main()
