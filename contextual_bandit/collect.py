"""Paired real-site browser experiment for contextual-bandit page loading policies.

Speed Index is estimated from 10-fps viewport screenshots. The scheduler is a
client-side request gate; it does not rewrite HTTP/3 priority frames at servers.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import random
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import pandas as pd
from PIL import Image
from playwright.async_api import TimeoutError as PlaywrightTimeoutError, async_playwright

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
DEFAULT_SOURCE = PROJECT / "page_runs_clean.csv"
ARMS = ("browser_order", "critical_first", "visual_first")
FIELDS = ["trial_id", "timestamp_utc", "url", "domain", "arm", "network_profile", "navigation_status",
          "error", "speed_index_ms_approx", "load_ms", "fcp_ms", "request_count", "total_network_bytes",
          "script_bytes", "stylesheet_bytes", "image_bytes", "font_bytes", "third_party_request_count",
          "context_total_bytes", "context_script_bytes", "context_requests", "context_image_share",
          "context_network_profile", "request_gate_enabled"]
INIT_JS = r"""
(() => {
  window.__cbVisibleImages = Object.create(null);
  const inspect = img => {
    try {
      const r = img.getBoundingClientRect();
      const visible = r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
      const key = img.currentSrc || img.src || img.getAttribute('src');
      if (key) window.__cbVisibleImages[key] = visible;
    } catch (_) {}
  };
  new MutationObserver(records => records.forEach(rec => {
    if (rec.type === 'attributes' && rec.target.tagName === 'IMG') inspect(rec.target);
    for (const node of rec.addedNodes || []) {
      if (node.nodeType !== 1) continue;
      if (node.tagName === 'IMG') inspect(node);
      node.querySelectorAll?.('img').forEach(inspect);
    }
  })).observe(document, {subtree:true, childList:true, attributes:true, attributeFilter:['src','srcset']});
})();
"""


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def load_urls(source: Path, count: int, seed: int) -> list[str]:
    d = pd.read_csv(source)
    d["domain"] = d.url.astype(str).map(host_of)
    d = d[d.domain != ""].drop_duplicates("domain")
    urls = d.url.tolist()
    rng = random.Random(seed)
    rng.shuffle(urls)
    return urls[:count]


def build_context_map(source: Path) -> dict[str, dict]:
    d = pd.read_csv(source)
    d["domain"] = d.url.astype(str).map(host_of)
    numeric = ["total_network_bytes", "script_bytes", "request_count", "image_bytes"]
    for name in numeric:
        d[name] = pd.to_numeric(d[name], errors="coerce")
    d = d.dropna(subset=numeric)
    contexts = {}
    for domain, rows in d.groupby("domain"):
        preferred = rows[rows.network_profile == "No_Throttle"]
        rowset = preferred if len(preferred) else rows
        contexts[domain] = {
            "total": float(rowset.total_network_bytes.median()),
            "script": float(rowset.script_bytes.median()),
            "requests": float(rowset.request_count.median()),
            "image_share": float(rowset.image_bytes.median() / max(rowset.total_network_bytes.median(), 1)),
            "network": "No_Throttle" if len(preferred) else str(rowset.network_profile.mode().iloc[0]),
        }
    return contexts


class RequestGate:
    """Release intercepted subrequests in short batches under the selected arm."""

    def __init__(self, page, arm: str, batch_ms: int = 35):
        self.page, self.arm, self.batch_ms = page, arm, batch_ms
        self.pending: list[tuple[int, int, object, asyncio.Future]] = []
        self.seq = 0
        self.ready = asyncio.Event()
        self.closed = False
        self.task = asyncio.create_task(self._dispatch())

    async def route(self, route):
        request = route.request
        if request.resource_type == "document":
            await route.continue_()
            return
        if self.arm == "visual_first" and request.resource_type.lower() == "image" and not getattr(self, "visibility_loaded", False):
            await self.capture_visibility()
        priority = self._priority(request.resource_type, request.url)
        future = asyncio.get_running_loop().create_future()
        self.pending.append((priority, self.seq, route, future))
        self.seq += 1
        self.ready.set()
        await future

    def _priority(self, resource_type: str, url: str) -> int:
        t = resource_type.lower()
        if self.arm == "browser_order":
            return 0
        critical = {"stylesheet": 0, "script": 1, "document": 0}
        if self.arm == "critical_first":
            return critical.get(t, 4 if t == "image" else 3 if t == "font" else 5)
        # visual_first: render blockers first, then images already identified in the viewport.
        if t in critical:
            return critical[t]
        if t == "image":
            return 2 if self.visible_cache.get(url, False) else 5
        return 3 if t == "font" else 4

    @property
    def visible_cache(self):
        if not hasattr(self, "_visible_cache"):
            self._visible_cache = {}
        return self._visible_cache

    async def capture_visibility(self) -> None:
        try:
            visible = await self.page.evaluate("() => window.__cbVisibleImages || {}")
            self.visible_cache.update({str(url): bool(flag) for url, flag in visible.items()})
        except Exception:
            pass
        self.visibility_loaded = True

    async def _dispatch(self):
        while not self.closed or self.pending:
            await self.ready.wait()
            await asyncio.sleep(self.batch_ms / 1000)
            batch, self.pending = self.pending, []
            self.ready.clear()
            batch.sort(key=lambda item: (item[0], item[1]))
            for _, _, route, future in batch:
                try:
                    await route.continue_()
                except Exception:
                    pass
                if not future.done():
                    future.set_result(None)

    async def stop(self):
        self.closed = True
        self.ready.set()
        await self.task


def screenshot_speed_index(frames: list[tuple[float, bytes]]) -> float | None:
    """Approximate SI using viewport pixel difference from the final screenshot."""
    if len(frames) < 2:
        return None
    try:
        initial = np.asarray(Image.open(__import__("io").BytesIO(frames[0][1])).convert("RGB").resize((160, 90)), dtype=np.float32)
        final = np.asarray(Image.open(__import__("io").BytesIO(frames[-1][1])).convert("RGB").resize((160, 90)), dtype=np.float32)
        total_visual_change = float(np.abs(initial - final).mean())
        if total_visual_change < 1.0:
            return None
        incomplete = []
        for _, data in frames:
            img = np.asarray(Image.open(__import__("io").BytesIO(data)).convert("RGB").resize((160, 90)), dtype=np.float32)
            # Normalize each frame's distance by the observed initial-to-final visual change.
            incomplete.append(float(np.clip(np.abs(img - final).mean() / total_visual_change, 0.0, 1.0)))
        times = [max(0.0, t - frames[0][0]) * 1000 for t, _ in frames]
        return float(sum(incomplete[i] * (times[i + 1] - times[i])
                         for i in range(len(times) - 1)))
    except Exception:
        return None


async def run_trial(browser, url: str, arm: str, timeout_ms: int) -> dict:
    context = await browser.new_context(viewport={"width": 1365, "height": 768}, service_workers="block")
    page = await context.new_page()
    await page.add_init_script(INIT_JS)
    cdp = await context.new_cdp_session(page)
    await cdp.send("Network.enable")
    reqs: dict[str, dict] = {}
    cdp.on("Network.requestWillBeSent", lambda e: reqs.__setitem__(e["requestId"], {
        "type": e.get("type", "Other"), "url": e["request"].get("url", ""), "bytes": 0, "failed": False}))
    cdp.on("Network.loadingFinished", lambda e: reqs.get(e["requestId"], {}).update(bytes=e.get("encodedDataLength", 0)))
    cdp.on("Network.loadingFailed", lambda e: reqs.get(e["requestId"], {}).update(failed=True))

    gate = RequestGate(page, arm)
    # Interception is enabled for every arm; the control releases requests FIFO.
    await page.route("**/*", gate.route)

    frames: list[tuple[float, bytes]] = []
    stop_capture = asyncio.Event()
    start = time.perf_counter()

    async def screenshot_loop():
        while not stop_capture.is_set():
            try:
                image = await page.screenshot(type="jpeg", quality=35, timeout=1500)
                frames.append((time.perf_counter(), image))
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_capture.wait(), timeout=0.1)
            except asyncio.TimeoutError:
                pass

    capture = asyncio.create_task(screenshot_loop())
    status, error, load_ms, fcp_ms = "success", "", None, None
    try:
        await page.goto(url, wait_until="load", timeout=timeout_ms)
        load_ms = await page.evaluate("performance.getEntriesByType('navigation')[0]?.loadEventEnd || null")
        fcp_ms = await page.evaluate("performance.getEntriesByName('first-contentful-paint')[0]?.startTime || null")
        await page.wait_for_timeout(350)
    except PlaywrightTimeoutError as exc:
        status, error = "timeout", str(exc).splitlines()[0][:200]
    except Exception as exc:
        status, error = "failed", str(exc).splitlines()[0][:200]
    stop_capture.set()
    await capture
    try:
        frames.append((time.perf_counter(), await page.screenshot(type="jpeg", quality=35, timeout=1500)))
    except Exception:
        pass
    await gate.stop()

    buckets = Counter()
    third_party = 0
    root_host = host_of(url)
    for item in reqs.values():
        kind = item["type"]
        buckets[kind] += int(item["bytes"] or 0)
        request_host = urlparse(item["url"]).hostname or ""
        third_party += int(bool(request_host and request_host.lower() != root_host))
    si = screenshot_speed_index(frames)
    await context.close()
    return {"trial_id": f"{int(time.time()*1000)}-{random.randrange(1_000_000)}",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(), "url": url, "domain": root_host, "arm": arm,
            "navigation_status": status, "error": error, "speed_index_ms_approx": si,
            "load_ms": load_ms, "fcp_ms": fcp_ms, "request_count": len(reqs),
            "total_network_bytes": sum(int(x["bytes"] or 0) for x in reqs.values()),
            "script_bytes": buckets["Script"], "stylesheet_bytes": buckets["Stylesheet"],
            "image_bytes": buckets["Image"], "font_bytes": buckets["Font"],
            "third_party_request_count": third_party, "request_gate_enabled": 1}


async def collect(urls: list[str], output: Path, source: Path, seed: int, timeout_ms: int):
    rows = []
    contexts = build_context_map(source)
    rng = random.Random(seed)
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        for i, url in enumerate(urls, 1):
            order = list(ARMS)
            rng.shuffle(order)
            print(f"[{i}/{len(urls)}] {url}; order={order}", flush=True)
            for arm in order:
                print(f"  {arm}: navigating", flush=True)
                row = await run_trial(browser, url, arm, timeout_ms)
                context = contexts.get(host_of(url), {})
                row.update({"network_profile": "No_Throttle", "context_total_bytes": context.get("total"),
                            "context_script_bytes": context.get("script"), "context_requests": context.get("requests"),
                            "context_image_share": context.get("image_share"),
                            "context_network_profile": context.get("network", "No_Throttle")})
                rows.append(row)
                print(f"    {row['navigation_status']}: SI~{row['speed_index_ms_approx']}, load={row['load_ms']} ms", flush=True)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
        await browser.close()
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--urls-file", type=Path, default=HERE / "websites.txt")
    parser.add_argument("--output", type=Path, default=HERE / "trials.csv")
    args = parser.parse_args()
    urls = load_urls(args.source, args.count, args.seed)
    args.urls_file.write_text("\n".join(urls) + "\n", encoding="utf-8")
    asyncio.run(collect(urls, args.output, args.source, args.seed, args.timeout_ms))


if __name__ == "__main__":
    main()
