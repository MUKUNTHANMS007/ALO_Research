"""Paired 25-domain Speed Index comparison using Playwright Chromium + Lighthouse.

Conditions: no extension, the LLM strategy advisor in automatic mode, and the
original ALO extension with its default settings. One Lighthouse navigation is
run per condition and domain in randomized condition order, each in a fresh
Chromium profile. Results and the PowerPoint are written beside this script.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import socket
import statistics
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DATASET = PROJECT / "page_runs_clean.csv"
ADVISOR_EXTENSION = PROJECT / "llm_strategy_extension" / "chrome_extension"
LEGACY_EXTENSION = PROJECT / "extension"
LIGHTHOUSE_CLI = Path(os.environ["TEMP"]) / "alo_lighthouse_cli" / "node_modules" / "lighthouse" / "cli" / "index.js"
RAW = HERE / "lighthouse_json"
CSV_PATH = HERE / "results.csv"
PPT_PATH = HERE / "speed_index_comparison.pptx"
CONDITIONS = ("Control (no extension)", "Advisor (automatic LLM)", "Legacy extension (defaults)")
FIELDS = [
    "url", "domain", "condition", "run_order_position", "status", "error", "final_url",
    "speed_index_ms", "fcp_ms", "lcp_ms", "performance_score", "lighthouse_version",
    "advisor_strategy", "advisor_reason", "advisor_error", "duration_s", "raw_report",
]


def selected_urls(limit: int = 25, offset: int = 0) -> list[str]:
    import pandas as pd

    frame = pd.read_csv(DATASET, usecols=["url"], low_memory=False)
    seen: set[str] = set()
    urls: list[str] = []
    for raw in frame["url"].dropna().astype(str):
        url = raw.strip()
        if not url.startswith(("http://", "https://")):
            continue
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if not host or host in seen:
            continue
        seen.add(host)
        urls.append(url)
        if len(urls) >= offset + limit:
            break
    selected = urls[offset:offset + limit]
    if len(selected) < limit:
        raise RuntimeError(f"Only found {len(selected)} URLs from offset {offset}; requested {limit}.")
    return selected


def urls_from_file(path: Path) -> list[str]:
    urls=[]
    seen=set()
    for line in path.read_text(encoding="utf-8").splitlines():
        url=line.strip()
        if not url or url.startswith("#"):
            continue
        host=(urlparse(url).hostname or "").lower().removeprefix("www.")
        if urlparse(url).scheme not in {"http","https"} or not host:
            raise ValueError(f"Invalid HTTP(S) URL in {path}: {url}")
        if host in seen:
            raise ValueError(f"Duplicate domain in {path}: {host}")
        seen.add(host); urls.append(url)
    return urls


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def extension_state(worker, label: str) -> dict:
    if worker is None:
        return {}
    if label == "Advisor (automatic LLM)":
        return worker.evaluate("chrome.storage.local.get(['strategy','recommendation','recommendation_error'])")
    return worker.evaluate("chrome.storage.local.get(['enabled','lazy','defer','media','fonts','link_prefetch'])")


def run_trial(playwright, url: str, condition: str, order: int, token: str) -> dict:
    domain = urlparse(url).hostname or "unknown"
    report_path = RAW / f"{token}_{condition.lower().replace(' ', '_').replace('(', '').replace(')', '')}.json"
    profile_ctx = tempfile.TemporaryDirectory(prefix="alo-si-profile-")
    context = None
    worker = None
    started = time.perf_counter()
    row = {
        "url": url, "domain": domain, "condition": condition, "run_order_position": order,
        "status": "error", "error": "", "final_url": "", "speed_index_ms": "", "fcp_ms": "",
        "lcp_ms": "", "performance_score": "", "lighthouse_version": "13.8.0",
        "advisor_strategy": "", "advisor_reason": "", "advisor_error": "", "duration_s": "",
        "raw_report": str(report_path.relative_to(HERE)),
    }
    try:
        port = free_port()
        args = [f"--remote-debugging-port={port}"]
        extension_dir = None
        if condition == "Advisor (automatic LLM)":
            extension_dir = ADVISOR_EXTENSION
        elif condition == "Legacy extension (defaults)":
            extension_dir = LEGACY_EXTENSION
        if extension_dir:
            args.extend([f"--disable-extensions-except={extension_dir}", f"--load-extension={extension_dir}"])

        context = playwright.chromium.launch_persistent_context(
            profile_ctx.name,
            channel="chromium",
            headless=True,
            viewport={"width": 1365, "height": 768},
            args=args,
        )
        workers = list(context.service_workers)
        if extension_dir and not workers:
            workers = [context.wait_for_event("serviceworker", timeout=30000)]
        if workers:
            worker = workers[0]
            if condition == "Advisor (automatic LLM)":
                worker.evaluate("chrome.storage.local.set({mode:'automatic',strategy:'balanced'})")
            elif condition == "Legacy extension (defaults)":
                worker.evaluate("chrome.storage.local.set({enabled:true,lazy:true,defer:true,media:true,fonts:true,link_prefetch:false})")

        node = shutil.which("node.exe") or shutil.which("node")
        if not node or not LIGHTHOUSE_CLI.is_file():
            raise RuntimeError(f"Lighthouse CLI or Node was not found: {LIGHTHOUSE_CLI}")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            node, str(LIGHTHOUSE_CLI), url, f"--port={port}", "--preset=desktop",
            "--throttling-method=provided", "--only-categories=performance", "--output=json",
            f"--output-path={report_path}", "--quiet",
        ]
        env = os.environ.copy()
        env["CHROME_PATH"] = playwright.chromium.executable_path
        completed = subprocess.run(command, capture_output=True, text=True, timeout=240, env=env)
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or completed.stdout or f"Lighthouse exit {completed.returncode}")[-1200:])
        report = json.loads(report_path.read_text(encoding="utf-8"))
        audits = report.get("audits", {})
        speed_index = audits.get("speed-index", {}).get("numericValue")
        if speed_index is None:
            raise RuntimeError("Lighthouse did not produce a Speed Index value.")
        row.update(
            status="ok",
            final_url=report.get("finalDisplayedUrl", ""),
            speed_index_ms=round(float(speed_index), 2),
            fcp_ms=round(float(audits["first-contentful-paint"]["numericValue"]), 2)
                if audits.get("first-contentful-paint", {}).get("numericValue") is not None else "",
            lcp_ms=round(float(audits["largest-contentful-paint"]["numericValue"]), 2)
                if audits.get("largest-contentful-paint", {}).get("numericValue") is not None else "",
            performance_score=round(float(report.get("categories", {}).get("performance", {}).get("score") or 0) * 100, 1),
        )
        if worker and condition == "Advisor (automatic LLM)":
            # The request starts at navigation. Give the local advisor up to 12s to save its decision.
            deadline = time.monotonic() + 12
            state = extension_state(worker, condition)
            while not state.get("recommendation") and not state.get("recommendation_error") and time.monotonic() < deadline:
                time.sleep(0.5)
                state = extension_state(worker, condition)
            recommendation = state.get("recommendation") or {}
            row["advisor_strategy"] = recommendation.get("strategy", state.get("strategy", ""))
            row["advisor_reason"] = recommendation.get("reason", "")
            row["advisor_error"] = state.get("recommendation_error", "")
        return row
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:800]}"
        return row
    finally:
        row["duration_s"] = round(time.perf_counter() - started, 2)
        if context:
            try:
                context.close()
            except Exception:
                pass
        profile_ctx.cleanup()


def write_csv(rows: list[dict]) -> None:
    HERE.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def valid_rows(rows: list[dict], condition: str) -> dict[str, dict]:
    return {r["domain"]: r for r in rows if r["condition"] == condition and r["status"] == "ok"}


def summarize(rows: list[dict]) -> dict:
    base = valid_rows(rows, CONDITIONS[0])
    result = {"valid": {c: len(valid_rows(rows, c)) for c in CONDITIONS}, "conditions": {}, "paired": {}}
    for condition in CONDITIONS:
        values = [float(r["speed_index_ms"]) for r in valid_rows(rows, condition).values()]
        result["conditions"][condition] = {
            "n": len(values), "median_ms": statistics.median(values) if values else None,
            "mean_ms": statistics.mean(values) if values else None,
        }
    for condition in CONDITIONS[1:]:
        measured = valid_rows(rows, condition)
        shared = sorted(set(base) & set(measured))
        deltas = [float(base[d]["speed_index_ms"]) - float(measured[d]["speed_index_ms"]) for d in shared]
        pcts = [d / float(base[domain]["speed_index_ms"]) * 100 for d, domain in zip(deltas, shared)
                if float(base[domain]["speed_index_ms"]) > 0]
        result["paired"][condition] = {
            "n": len(shared), "median_ms_saved": statistics.median(deltas) if deltas else None,
            "mean_ms_saved": statistics.mean(deltas) if deltas else None,
            "median_pct_saved": statistics.median(pcts) if pcts else None,
            "wins": sum(d > 0 for d in deltas), "ties": sum(d == 0 for d in deltas),
            "losses": sum(d < 0 for d in deltas), "deltas": dict(zip(shared, deltas)),
        }
    recs: dict[str, int] = {}
    for r in rows:
        if r["condition"] == CONDITIONS[1] and r.get("advisor_strategy"):
            recs[r["advisor_strategy"]] = recs.get(r["advisor_strategy"], 0) + 1
    result["advisor_strategies"] = recs
    result["advisor_failures"] = sum(bool(r.get("advisor_error")) for r in rows if r["condition"] == CONDITIONS[1])
    return result


def fmt(value, suffix=" ms") -> str:
    return "n/a" if value is None or value == "" else f"{float(value):,.0f}{suffix}"


def generate_ppt(rows: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Inches, Pt

    summary = summarize(rows)
    baselines = valid_rows(rows, CONDITIONS[0])
    advisor = valid_rows(rows, CONDITIONS[1])
    legacy = valid_rows(rows, CONDITIONS[2])
    paired_domains = sorted(set(baselines) & set(advisor) & set(legacy))
    colors = {CONDITIONS[0]: "#64748b", CONDITIONS[1]: "#0f766e", CONDITIONS[2]: "#2563eb"}
    labels = ["No extension", "Advisor (LLM)", "Legacy ALO"]
    # Show medians rather than a distribution: there is one observation per page/condition.
    plt.figure(figsize=(9, 4.5))
    medians = [summary["conditions"][c]["median_ms"] for c in CONDITIONS]
    bars = plt.bar(labels, [v or 0 for v in medians], color=[colors[c] for c in CONDITIONS], width=0.58)
    plt.ylabel("Lighthouse Speed Index (ms; lower is faster)")
    plt.title("Median Speed Index across valid page runs")
    plt.grid(axis="y", alpha=.2)
    for bar, value in zip(bars, medians):
        if value is not None:
            plt.text(bar.get_x()+bar.get_width()/2, bar.get_height(), f"{value:,.0f} ms", ha="center", va="bottom", fontsize=10)
    plt.tight_layout()
    median_chart = HERE / "median_speed_index.png"
    plt.savefig(median_chart, dpi=170)
    plt.close()

    domain_chart_paths = []
    for condition, short, color in [(CONDITIONS[1], "advisor", colors[CONDITIONS[1]]), (CONDITIONS[2], "legacy", colors[CONDITIONS[2]])]:
        paired = summary["paired"][condition]["deltas"]
        sites = list(paired)
        deltas = [paired[d] for d in sites]
        fig, ax = plt.subplots(figsize=(10, 6.2))
        y = list(range(len(sites)))
        ax.barh(y, deltas, color=[color if d >= 0 else "#d97706" for d in deltas])
        ax.axvline(0, color="#0f172a", linewidth=1)
        ax.set_yticks(y, [s[:25] for s in sites], fontsize=8)
        ax.invert_yaxis()
        ax.set_xlabel("Speed Index saved vs no extension (ms; positive = faster)")
        ax.set_title(f"Per-domain paired change: {short.title()} vs baseline")
        ax.grid(axis="x", alpha=.2)
        fig.tight_layout()
        path = HERE / f"paired_delta_{short}.png"
        fig.savefig(path, dpi=155)
        plt.close(fig)
        domain_chart_paths.append((condition, path))

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    ink = RGBColor(15, 36, 59)
    teal = RGBColor(15, 118, 110)
    muted = RGBColor(86, 105, 123)
    bg = RGBColor(248, 250, 252)

    def base_slide(title: str, kicker: str = "ALO RESEARCH · SPEED INDEX EXPERIMENT"):
        slide = prs.slides.add_slide(blank)
        slide.background.fill.solid(); slide.background.fill.fore_color.rgb = bg
        top = slide.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(.16))
        top.fill.solid(); top.fill.fore_color.rgb = teal; top.line.fill.background()
        box = slide.shapes.add_textbox(Inches(.55), Inches(.35), Inches(12.1), Inches(.27))
        tf = box.text_frame; tf.text = kicker
        tf.paragraphs[0].font.size = Pt(9); tf.paragraphs[0].font.bold = True; tf.paragraphs[0].font.color.rgb = teal
        title_box = slide.shapes.add_textbox(Inches(.55), Inches(.72), Inches(12.2), Inches(.52))
        p = title_box.text_frame.paragraphs[0]; p.text = title; p.font.size = Pt(24); p.font.bold = True; p.font.color.rgb = ink
        footer = slide.shapes.add_textbox(Inches(.55), Inches(7.17), Inches(12), Inches(.18))
        fp = footer.text_frame.paragraphs[0]; fp.text = f"Generated {datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %H:%M IST')} · Lighthouse 13.8.0"
        fp.font.size = Pt(8); fp.font.color.rgb = muted
        return slide

    def add_body(slide, text: str, x=.65, y=1.42, w=12.0, h=5.4, size=16, color=ink):
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = shape.text_frame; tf.word_wrap = True
        for i, line in enumerate(text.split("\n")):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = line; p.font.size = Pt(size); p.font.color.rgb = color; p.space_after = Pt(10)
        return shape

    # Cover
    slide = prs.slides.add_slide(blank); slide.background.fill.solid(); slide.background.fill.fore_color.rgb = ink
    band = slide.shapes.add_shape(1, 0, Inches(5.75), prs.slide_width, Inches(1.75))
    band.fill.solid(); band.fill.fore_color.rgb = teal; band.line.fill.background()
    t = slide.shapes.add_textbox(Inches(.85), Inches(1.25), Inches(11.7), Inches(1.65))
    p = t.text_frame.paragraphs[0]; p.text = "Browser Extension\nSpeed Index Comparison"; p.font.size = Pt(36); p.font.bold = True; p.font.color.rgb = RGBColor(255,255,255)
    sub = slide.shapes.add_textbox(Inches(.9), Inches(3.25), Inches(11), Inches(.8))
    p = sub.text_frame.paragraphs[0]; p.text = "Playwright Chromium + Lighthouse · 25 domains · three conditions"; p.font.size = Pt(19); p.font.color.rgb = RGBColor(219,234,254)
    date = slide.shapes.add_textbox(Inches(.9), Inches(6.35), Inches(11), Inches(.4))
    p = date.text_frame.paragraphs[0]; p.text = datetime.now(ZoneInfo('Asia/Kolkata')).strftime("12 December 2026") if False else datetime.now(ZoneInfo('Asia/Kolkata')).strftime("%d %B %Y") + " · Asia/Kolkata"; p.font.size = Pt(14); p.font.color.rgb = RGBColor(255,255,255)

    # Summary
    slide = base_slide("Results at a glance")
    chart_left = Inches(.55); chart_top = Inches(1.5)
    slide.shapes.add_picture(str(median_chart), chart_left, chart_top, width=Inches(7.2))
    paired_text = []
    for condition in CONDITIONS[1:]:
        stat = summary["paired"][condition]
        paired_text.append(f"{condition.split(' (')[0]}\nMedian saved: {fmt(stat['median_ms_saved'])}\nFaster on {stat['wins']}/{stat['n']} paired pages")
    add_body(slide, "\n\n".join(paired_text), x=8.1, y=1.75, w=4.55, h=4.5, size=17)
    add_body(slide, "Speed Index is reported in milliseconds; lower is faster. Each bar uses all successful runs for that condition.", x=.7, y=6.25, w=11.9, h=.5, size=10, color=muted)

    # Design and metric
    slide = base_slide("Experiment design and measurement")
    design = (
        f"Pages: 25 selected hostnames from {DATASET.name}; financial/payment services and marketplaces were excluded. The sample covers news, knowledge, media, social, and technology sites.\n"
        "Conditions: Chromium without an extension; Strategy Advisor extension in automatic mode; original ALO extension with its default settings.\n"
        "Pairing: the same 25 URLs are tested in all three conditions. Condition order is shuffled per page using a fixed seed.\n"
        "Isolation: a fresh Playwright persistent profile for every visit, with the corresponding unpacked extension loaded when needed.\n"
        "Metric: Lighthouse captures visual frames during load and computes Speed Index from visual progression (Speedline). Desktop preset; provided/unthrottled network. Docs: https://developer.chrome.com/docs/lighthouse/performance/speed-index/\n"
        "Advisor: Groq can choose a strategy for each page. The saved choice and any recommendation error are recorded per run.\n"
        "Older extension: uses its shipped defaults; link prefetch is off by default. The old local API on port 8000 was not running during this experiment."
    )
    add_body(slide, design, size=15)

    # Paired deltas
    for condition, path in domain_chart_paths:
        stat = summary["paired"][condition]
        title = "Advisor extension: paired page differences" if condition == CONDITIONS[1] else "Original extension: paired page differences"
        slide = base_slide(title)
        slide.shapes.add_picture(str(path), Inches(.55), Inches(1.35), width=Inches(12.1), height=Inches(5.55))
        add_body(slide, f"Positive values mean the extension had a lower Speed Index. Paired sample: {stat['n']} pages; wins/ties/losses: {stat['wins']}/{stat['ties']}/{stat['losses']}; median saved: {fmt(stat['median_ms_saved'])}.", x=.65, y=6.85, w=12, h=.3, size=9, color=muted)

    # Per-site data table in two slides
    for start in (0, 13):
        sites = paired_domains[start:start+13]
        slide = base_slide(f"Per-domain Speed Index · pages {start+1}–{start+len(sites)}")
        table = slide.shapes.add_table(len(sites)+1, 5, Inches(.5), Inches(1.45), Inches(12.3), Inches(5.2)).table
        widths = [3.4, 1.8, 1.9, 1.9, 2.3]
        for i, width in enumerate(widths): table.columns[i].width = Inches(width)
        headers = ["Domain", "No extension", "Advisor", "Legacy", "Advisor saved"]
        for c, text in enumerate(headers):
            cell=table.cell(0,c); cell.text=text; cell.fill.solid(); cell.fill.fore_color.rgb=ink
            cell.vertical_anchor=MSO_ANCHOR.MIDDLE
            for run in cell.text_frame.paragraphs[0].runs:
                run.font.bold=True; run.font.size=Pt(10); run.font.color.rgb=RGBColor(255,255,255)
        for r_i, domain in enumerate(sites,1):
            b=float(baselines[domain]["speed_index_ms"]); a=float(advisor[domain]["speed_index_ms"]); l=float(legacy[domain]["speed_index_ms"])
            vals=[domain,fmt(b),fmt(a),fmt(l),fmt(b-a)]
            for c,text in enumerate(vals):
                cell=table.cell(r_i,c); cell.text=text; cell.fill.solid(); cell.fill.fore_color.rgb=RGBColor(255,255,255) if r_i%2 else RGBColor(239,246,250)
                cell.vertical_anchor=MSO_ANCHOR.MIDDLE
                for run in cell.text_frame.paragraphs[0].runs:
                    run.font.size=Pt(9); run.font.color.rgb=ink
        add_body(slide,"Saved = baseline SI − extension SI; positive is faster. Rows appear only when all three conditions produced an SI value.",x=.6,y=6.75,w=12,h=.35,size=9,color=muted)

    # Advisor decisions and caveats
    slide = base_slide("What the advisor selected")
    choices = summary["advisor_strategies"]
    choice_text = "\n".join(f"{key.replace('_',' ').title()}: {value}" for key,value in sorted(choices.items())) or "No saved strategy recommendations."
    failure_count=summary["advisor_failures"]
    note=(f"Saved recommendations by strategy (successful count):\n{choice_text}\n\n"
          f"Recommendation failures recorded: {failure_count}. Runs without a saved choice are not counted above.\n\n"
          "The extension starts with its stored/default strategy and requests the LLM decision after navigation begins. A late recommendation may arrive after much of the visual load has completed; this experiment records the runtime behavior as implemented.")
    add_body(slide,note,size=16)

    slide = base_slide("Limitations and interpretation")
    caveats=(
        "One run per page and condition: results are directional; they do not estimate run-to-run variance or establish statistical significance.\n"
        "Sites can change content, ads, experiments, geolocation, bot checks, and server load between visits. A clean profile also changes cookie and cache state.\n"
        "Network conditions were not simulated or throttled; the same machine/network was used sequentially. Lighthouse runs can still vary with live network congestion.\n"
        "Speed Index describes visual progress, not click-to-navigation speed, total transferred data, or the causal effect of one specific hint.\n"
        "The legacy extension's link-prefetch checkbox defaults off, and its localhost:8000 API was unavailable. Its default page hints were measured, not its optional prefetch mode.\n"
        "See results.csv and the Lighthouse JSON files for per-run values and failures. Failed or blocked pages are retained as rows and excluded from valid-pair summaries."
    )
    add_body(slide,caveats,size=14)
    prs.save(PPT_PATH)


def write_markdown(rows: list[dict]) -> None:
    summary=summarize(rows)
    lines=["# 25-domain extension Speed Index experiment", "", f"Generated: {datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%Y-%m-%d %H:%M IST')}", "",
           "Lighthouse Speed Index, in milliseconds; lower is faster. One Lighthouse run per URL and condition.", "",
           "| Condition | Valid runs | Median SI | Mean SI |", "|---|---:|---:|---:|"]
    for c in CONDITIONS:
        s=summary["conditions"][c]
        lines.append(f"| {c} | {s['n']} | {fmt(s['median_ms'])} | {fmt(s['mean_ms'])} |")
    lines += ["", "## Paired comparisons vs no extension", "", "| Condition | Paired pages | Median saved | Mean saved | Faster | Same | Slower |", "|---|---:|---:|---:|---:|---:|---:|"]
    for c in CONDITIONS[1:]:
        s=summary["paired"][c]
        lines.append(f"| {c} | {s['n']} | {fmt(s['median_ms_saved'])} | {fmt(s['mean_ms_saved'])} | {s['wins']} | {s['ties']} | {s['losses']} |")
    lines += ["", "## Interpretation notes", "", "- One observation per page and condition; directional only, no statistical significance claim.",
              "- Lighthouse desktop preset, provided network mode, fresh profile per visit, shuffled condition order per domain.",
              "- The advisor ran in automatic mode and saved strategy decisions are recorded in results.csv.",
              "- The older extension was tested with default toggles (link prefetch off). Its localhost:8000 service was unavailable.",
              "- Raw Lighthouse JSON reports are in lighthouse_json/."]
    (HERE/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--limit",type=int,default=25)
    parser.add_argument("--offset",type=int,default=0,help="Skip this many distinct CSV domains; non-zero appends to existing results.csv")
    parser.add_argument("--urls-file",type=Path,help="Use an explicit newline-delimited URL list instead of selecting from the CSV")
    parser.add_argument("--append",action="store_true",help="Append new trial results to an existing results.csv")
    parser.add_argument("--report-only",action="store_true",help="Regenerate PPT and summary from existing results.csv")
    args=parser.parse_args()
    if args.report_only:
        with CSV_PATH.open(newline="",encoding="utf-8-sig") as stream: rows=list(csv.DictReader(stream))
        write_markdown(rows); generate_ppt(rows)
        print(f"Wrote {PPT_PATH}"); return
    default_safe_list=HERE/"cohort_urls.txt"
    urls=urls_from_file(args.urls_file) if args.urls_file else (
        urls_from_file(default_safe_list) if default_safe_list.is_file() else selected_urls(args.limit,args.offset))
    RAW.mkdir(parents=True,exist_ok=True)
    rng=random.Random(args.seed)
    rows=[]
    if args.append or args.offset:
        if not CSV_PATH.is_file():
            raise RuntimeError("Cannot append replacement domains: results.csv does not exist.")
        with CSV_PATH.open(newline="",encoding="utf-8-sig") as stream:
            rows=list(csv.DictReader(stream))
    print(f"Starting {len(urls)} additional URLs x {len(CONDITIONS)} conditions = {len(urls)*len(CONDITIONS)} Lighthouse Speed Index runs.",flush=True)
    with sync_playwright() as playwright:
        for index,url in enumerate(urls,1):
            order=list(CONDITIONS); rng.shuffle(order)
            host=urlparse(url).hostname or f"site{index}"
            token=f"{index:02d}_{host.replace('.','_')}"
            print(f"[{index}/{len(urls)}] {url}",flush=True)
            for position,condition in enumerate(order,1):
                print(f"  {position}/{len(order)} {condition} ...",flush=True)
                row=run_trial(playwright,url,condition,position,token)
                rows.append(row); write_csv(rows)
                if row["status"]=="ok":
                    print(f"    SI={row['speed_index_ms']} ms; strategy={row['advisor_strategy'] or 'n/a'}; {row['duration_s']} s",flush=True)
                else:
                    print(f"    FAILED: {row['error']}",flush=True)
                time.sleep(0.5)
    visited=[]
    for row in rows:
        if row["url"] not in visited: visited.append(row["url"])
    (HERE/"urls.txt").write_text("\n".join(visited)+"\n",encoding="utf-8")
    write_markdown(rows); generate_ppt(rows)
    print(f"Finished. PPT: {PPT_PATH}; CSV: {CSV_PATH}; summary: {HERE/'summary.md'}",flush=True)


if __name__=="__main__":
    main()
