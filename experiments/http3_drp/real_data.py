"""Load real browser captures into page/resource workloads for experiments."""
from __future__ import annotations

import csv
import math
from pathlib import Path

from simulate import Context, Resource


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def bucket(value: float, low: float, high: float) -> str:
    return "low" if value < low else "high" if value >= high else "mid"


def load_workloads(pages_path: Path, resources_path: Path):
    resources_by_page: dict[str, list[dict[str, str]]] = {}
    for row in read_csv(resources_path):
        resources_by_page.setdefault(row["page_id"], []).append(row)

    workloads = []
    for page in read_csv(pages_path):
        if page["status"] != "success":
            continue
        entries = resources_by_page.get(page["page_id"], [])
        if not entries:
            continue
        resources = []
        for item in entries:
            kind = item["resource_type"]
            size_kb = max(1, math.ceil(int(item["encoded_bytes"] or 0) / 1024))
            critical = kind in {"document", "stylesheet"} or (kind == "script" and item["third_party"] == "0")
            dependency = {"document": 0, "stylesheet": 1, "script": 2, "font": 2}.get(kind, 3)
            resources.append(Resource(kind, size_kb, critical, dependency))
        total_bytes = max(int(page["total_bytes"] or 0), 1)
        load_ms = float(page["load_ms"] or 0)
        # Coarse replay inputs; setup time isn't pure RTT and effective rate is
        # inferred from transferred bytes/load time rather than measured link capacity.
        setup = float(page["connection_setup_ms"] or 40)
        rate_kbps = max(300, min(25000, total_bytes * 8 / max(load_ms, 100)))
        context = Context("observed", "desktop_chrome", max(1, round(setup)), round(rate_kbps), 0.05)
        critical_bytes = sum(r.size_kb for r in resources if r.critical)
        image_bytes = sum(r.size_kb for r in resources if r.kind == "image")
        all_bytes = max(sum(r.size_kb for r in resources), 1)
        state = ("desktop_chrome", bucket(critical_bytes / all_bytes, 0.2, 0.6),
                 bucket(image_bytes / all_bytes, 0.2, 0.6), bucket(len(resources), 30, 100))
        workloads.append({"page_id": page["page_id"], "host": page["host"], "context": context,
                          "state": state, "resources": resources,
                          "observed_fcp_ms": page["fcp_ms"], "observed_load_ms": page["load_ms"]})
    return workloads
