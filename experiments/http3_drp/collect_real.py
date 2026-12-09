"""Visit real public sites and record browser-measured page/resource features.

This collects observations only. It does not change third-party server scheduling.
Run from ALO_Research with the project's virtual environment.
"""
from __future__ import annotations

import argparse
import csv
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_URLS = ROOT / "test_urls.txt"
OUT = Path(__file__).resolve().parent
PAGE_FIELDS = ["page_id", "timestamp_utc", "requested_url", "final_url", "host", "status", "error",
               "ttfb_ms", "fcp_ms", "lcp_ms", "dcl_ms", "load_ms", "request_count", "failed_count",
               "total_bytes", "third_party_count", "script_bytes", "stylesheet_bytes", "image_bytes",
               "font_bytes", "xhr_fetch_bytes", "other_bytes", "connection_setup_ms", "user_agent"]
RESOURCE_FIELDS = ["page_id", "host", "resource_type", "encoded_bytes", "failed", "third_party"]
INIT = """window.__alo={fcp:null,lcp:null};
new PerformanceObserver(l=>{for(const e of l.getEntries())if(e.name==='first-contentful-paint')__alo.fcp=e.startTime}).observe({type:'paint',buffered:true});
new PerformanceObserver(l=>{for(const e of l.getEntries())__alo.lcp=e.startTime}).observe({type:'largest-contentful-paint',buffered:true});"""
BUCKET = {"Document": "document", "Script": "script", "Stylesheet": "stylesheet", "Image": "image",
          "Font": "font", "XHR": "xhr_fetch", "Fetch": "xhr_fetch", "Media": "other"}


def parse_urls(path: Path, limit: int | None) -> list[str]:
    urls = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        value = raw.strip()
        if not value or value.startswith("#"):
            continue
        if not value.startswith(("https://", "http://")):
            value = "https://" + value
        urls.append(value)
    return urls[:limit] if limit else urls


def visit(browser, url: str, timeout_ms: int) -> tuple[dict, list[dict]]:
    page_id = str(uuid.uuid4())
    context = browser.new_context(viewport={"width": 1366, "height": 768}, service_workers="block")
    page = context.new_page()
    page.add_init_script(INIT)
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    reqs: dict[str, dict] = {}
    cdp.on("Network.requestWillBeSent", lambda e: reqs.__setitem__(e["requestId"], {
        "type": e.get("type", "Other"), "url": e["request"]["url"], "bytes": 0, "failed": False}))
    cdp.on("Network.loadingFinished", lambda e: reqs.get(e["requestId"], {}).update(bytes=e.get("encodedDataLength", 0)))
    cdp.on("Network.loadingFailed", lambda e: reqs.get(e["requestId"], {}).update(failed=True))
    status, error = "success", ""
    try:
        page.goto(url, wait_until="load", timeout=timeout_ms)
        page.wait_for_timeout(1500)
    except PlaywrightTimeoutError as exc:
        status, error = "timeout", str(exc).splitlines()[0][:240]
    except Exception as exc:
        status, error = "error", str(exc).splitlines()[0][:240]

    final_url = page.url
    host = urlparse(final_url).netloc
    try:
        metrics = page.evaluate("""() => {const n=performance.getEntriesByType('navigation')[0];
          return {fcp:window.__alo?.fcp,lcp:window.__alo?.lcp,ttfb:n?.responseStart,dcl:n?.domContentLoadedEventEnd,load:n?.loadEventEnd,
          ua:navigator.userAgent}}""")
    except Exception:
        metrics = {}
    try:
        connection_setup = page.evaluate("performance.getEntriesByType('navigation')[0]?.connectEnd-performance.getEntriesByType('navigation')[0]?.connectStart")
    except Exception:
        connection_setup = None

    resources = []
    totals = {"script": 0, "stylesheet": 0, "image": 0, "font": 0, "xhr_fetch": 0, "other": 0}
    for item in reqs.values():
        resource_host = urlparse(item["url"]).netloc
        kind = BUCKET.get(item["type"], "other")
        size = int(item["bytes"] or 0)
        if kind in totals:
            totals[kind] += size
        resources.append({"page_id": page_id, "host": host, "resource_type": kind,
                          "encoded_bytes": size, "failed": int(item["failed"]),
                          "third_party": int(bool(resource_host and resource_host != host))})
    row = {"page_id": page_id, "timestamp_utc": datetime.now(timezone.utc).isoformat(),
           "requested_url": url, "final_url": final_url, "host": host, "status": status, "error": error,
           "ttfb_ms": metrics.get("ttfb"), "fcp_ms": metrics.get("fcp"), "lcp_ms": metrics.get("lcp"),
           "dcl_ms": metrics.get("dcl"), "load_ms": metrics.get("load"), "request_count": len(reqs),
           "failed_count": sum(bool(x["failed"]) for x in reqs.values()),
           "total_bytes": sum(int(x["bytes"] or 0) for x in reqs.values()),
           "third_party_count": sum(x["third_party"] for x in resources), **{f"{k}_bytes": v for k, v in totals.items()},
           "connection_setup_ms": connection_setup, "user_agent": metrics.get("ua", "")}
    context.close()
    return row, resources


def append_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists() and path.stat().st_size > 0
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--urls", type=Path, default=DEFAULT_URLS)
    parser.add_argument("--limit", type=int, default=10, help="maximum sites per run (default: 10)")
    parser.add_argument("--timeout-ms", type=int, default=35000)
    parser.add_argument("--pages-output", type=Path, default=OUT / "real_pages.csv")
    parser.add_argument("--resources-output", type=Path, default=OUT / "real_resources.csv")
    args = parser.parse_args()
    urls = parse_urls(args.urls, args.limit)
    page_rows, resource_rows = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for i, url in enumerate(urls, 1):
            print(f"[{i}/{len(urls)}] Visiting {url}", flush=True)
            row, resources = visit(browser, url, args.timeout_ms)
            page_rows.append(row)
            resource_rows.extend(resources)
            print(f"  {row['status']}: {row['request_count']} requests, {row['total_bytes']} bytes, "
                  f"FCP={row['fcp_ms']} ms, load={row['load_ms']} ms", flush=True)
        browser.close()
    append_csv(args.pages_output, PAGE_FIELDS, page_rows)
    append_csv(args.resources_output, RESOURCE_FIELDS, resource_rows)
    print(f"Saved {len(page_rows)} page rows and {len(resource_rows)} resource rows.")


if __name__ == "__main__":
    main()
