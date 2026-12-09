"""Collect fresh, real-browser page features from domains in page_runs_clean.csv."""
from __future__ import annotations

import argparse
import csv
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
DATA = PROJECT / "page_runs_clean.csv"
URL_FIELDS = ["url", "network_profile", "page_load_time_ms", "request_count", "total_network_bytes",
              "document_bytes", "script_bytes", "stylesheet_bytes", "image_bytes", "font_bytes",
              "xhr_fetch_bytes", "media_bytes", "other_bytes", "dom_node_count", "third_party_request_count",
              "navigation_status", "error_message", "captured_at_utc"]
TYPE_BUCKET = {"Document": "document", "Script": "script", "Stylesheet": "stylesheet", "Image": "image",
               "Font": "font", "XHR": "xhr_fetch", "Fetch": "xhr_fetch", "Media": "media"}
INIT_JS = """window.__rlLoad={};
new PerformanceObserver(list=>{for(const e of list.getEntries())if(e.name==='first-contentful-paint')window.__rlLoad.fcp=e.startTime}).observe({type:'paint',buffered:true});"""


def select_urls(source: Path, count: int, seed: int) -> list[str]:
    domain_urls: dict[str, str] = {}
    frequency: Counter[str] = Counter()
    with source.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            raw = (row.get("url") or "").strip()
            parsed = urlparse(raw if "://" in raw else "https://" + raw)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            host = parsed.netloc.lower()
            frequency[host] += 1
            domain_urls.setdefault(host, parsed.geturl())
    # Favor domains represented in the source data, but randomize equal-frequency ties reproducibly.
    hosts = list(domain_urls)
    rng = random.Random(seed)
    rng.shuffle(hosts)
    hosts.sort(key=lambda host: frequency[host], reverse=True)
    return [domain_urls[host] for host in hosts[:count]]


def visit(browser, url: str, timeout_ms: int) -> dict:
    context = browser.new_context(viewport={"width": 1366, "height": 768}, service_workers="block")
    page = context.new_page()
    page.add_init_script(INIT_JS)
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    requests: dict[str, dict] = {}

    def started(event):
        requests[event["requestId"]] = {"type": event.get("type", "Other"),
                                        "url": event["request"].get("url", ""), "bytes": 0, "failed": False}

    cdp.on("Network.requestWillBeSent", started)
    cdp.on("Network.loadingFinished", lambda event: requests.get(event["requestId"], {}).update(
        bytes=event.get("encodedDataLength", 0)))
    cdp.on("Network.loadingFailed", lambda event: requests.get(event["requestId"], {}).update(failed=True))

    status, error = "success", ""
    try:
        page.goto(url, wait_until="load", timeout=timeout_ms)
        page.wait_for_timeout(800)
    except PlaywrightTimeoutError as exc:
        status, error = "timeout", str(exc).splitlines()[0][:240]
    except Exception as exc:
        status, error = "failed", str(exc).splitlines()[0][:240]

    final_url = page.url if page.url.startswith(("http://", "https://")) else url
    page_host = urlparse(final_url).netloc.lower()
    buckets = {name: 0 for name in ("document", "script", "stylesheet", "image", "font", "xhr_fetch", "media", "other")}
    third_party_request_count = 0
    for req in requests.values():
        kind = TYPE_BUCKET.get(req["type"], "other")
        buckets[kind] += int(req["bytes"] or 0)
        host = urlparse(req["url"]).netloc.lower()
        third_party_request_count += int(bool(host and host != page_host))
    try:
        metrics = page.evaluate("""() => {const n=performance.getEntriesByType('navigation')[0];
          return {load:n?.loadEventEnd||null, nodes:document.getElementsByTagName('*').length};} """)
    except Exception:
        metrics = {}
    context.close()
    return {"url": url, "network_profile": "No_Throttle", "page_load_time_ms": metrics.get("load"),
            "request_count": len(requests), "total_network_bytes": sum(buckets.values()),
            **{f"{k}_bytes": v for k, v in buckets.items()}, "dom_node_count": metrics.get("nodes"),
            "third_party_request_count": third_party_request_count, "navigation_status": status,
            "error_message": error, "captured_at_utc": datetime.now(timezone.utc).isoformat()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DATA)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--timeout-ms", type=int, default=40000)
    parser.add_argument("--urls-file", type=Path, default=HERE / "websites.txt")
    parser.add_argument("--output", type=Path, default=HERE / "live_sites.csv")
    args = parser.parse_args()

    urls = select_urls(args.source, args.count, args.seed)
    if len(urls) < 2:
        raise SystemExit("Could not find enough valid domains in page_runs_clean.csv")
    args.urls_file.write_text("\n".join(urls) + "\n", encoding="utf-8")
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for idx, url in enumerate(urls, 1):
            print(f"[{idx}/{len(urls)}] {url}", flush=True)
            row = visit(browser, url, args.timeout_ms)
            rows.append(row)
            print(f"  {row['navigation_status']}: {row['request_count']} requests, "
                  f"{row['total_network_bytes']} bytes, load={row['page_load_time_ms']} ms", flush=True)
        browser.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=URL_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    ok = sum(row["navigation_status"] == "success" and row["page_load_time_ms"] is not None for row in rows)
    print(f"Saved {len(rows)} visits ({ok} with load-time measurements) to {args.output}")


if __name__ == "__main__":
    main()
