"""Local LLM bridge and shared page-history/strategy context for the extension."""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_CSV = HERE.parent / "page_runs_clean.csv"
STRATEGIES = {
    "balanced": {
        "label": "Balanced",
        "description": "Lazy-load offscreen images and frames, avoid eager media downloads, and add a Google Fonts preconnect when relevant.",
        "actions": ["lazy_images", "lazy_iframes", "limit_media_preload", "google_fonts_preconnect"],
    },
    "visual_first": {
        "label": "Visual first",
        "description": "Prioritize visible content: lazy-load offscreen images and frames, keep media preload behavior, and preconnect Google Fonts when relevant.",
        "actions": ["lazy_images", "lazy_iframes", "google_fonts_preconnect"],
    },
    "bandwidth_saver": {
        "label": "Bandwidth saver",
        "description": "Reduce initial transfer hints by lazy-loading images and frames and disabling eager media preload; skip the font preconnect.",
        "actions": ["lazy_images", "lazy_iframes", "limit_media_preload"],
    },
    "navigation_ready": {
        "label": "Navigation ready",
        "description": "Use balanced page hints and add browser prefetch hints for up to 20 eligible same-origin links.",
        "actions": ["lazy_images", "lazy_iframes", "limit_media_preload", "google_fonts_preconnect", "same_origin_prefetch_hints"],
    },
}


def load_local_env() -> None:
    """Read simple KEY=value settings without requiring python-dotenv."""
    path = HERE / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def history_frame() -> pd.DataFrame:
    path = Path(os.getenv("ALO_HISTORY_CSV", str(DEFAULT_CSV))).expanduser()
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, low_memory=False)
    except Exception:
        return pd.DataFrame()


def domain_for(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.").rstrip(".")


def profile_for(url: str, signals: dict | None = None) -> dict:
    frame = history_frame()
    host = domain_for(url)
    matching = pd.DataFrame()
    if not frame.empty and "url" in frame:
        domains = frame["url"].fillna("").astype(str).map(domain_for)
        matching = frame.loc[domains == host]
        if matching.empty:
            # Include subdomains for records and live URLs that differ only by www/blog prefixes.
            matching = frame.loc[domains.map(lambda d: bool(d) and (host.endswith("." + d) or d.endswith("." + host)))]
    network = (signals or {}).get("network_type")
    wanted = "Slow_3G" if network == "3g" else "Fast_4G" if network in {"4g", "5g"} else None
    if wanted and not matching.empty and "network_profile" in matching:
        by_network = matching.loc[matching["network_profile"] == wanted]
        if not by_network.empty:
            matching = by_network
    metrics = ["page_load_time_ms", "request_count", "total_network_bytes", "document_bytes", "script_bytes",
               "stylesheet_bytes", "image_bytes", "font_bytes", "xhr_fetch_bytes", "media_bytes", "other_bytes",
               "dom_node_count", "third_party_hosts", "js_heap_used_mb", "script_duration_ms", "layout_duration_ms"]
    aggregate = {}
    if not matching.empty:
        for col in metrics:
            if col in matching:
                values = pd.to_numeric(matching[col], errors="coerce").dropna()
                if len(values):
                    aggregate[col] = round(float(values.median()), 2)
    return {
        "domain": host,
        "history_rows": int(len(matching)),
        "network_profile_filter": wanted,
        "historical_medians": aggregate,
        "live_browser_signals": signals or {},
        "available_csv_features": [c for c in metrics if c in frame.columns],
        "dataset_path": str(Path(os.getenv("ALO_HISTORY_CSV", str(DEFAULT_CSV))).expanduser()),
    }


def strategies() -> list[dict]:
    return [{"id": key, **value} for key, value in STRATEGIES.items()]


def llm_recommendation(profile: dict) -> dict:
    load_local_env()
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Groq is not configured. Set GROQ_API_KEY in llm_strategy_extension/.env.")
    criteria = {
        "balanced": "Use for mixed page content or when the evidence does not strongly favor another strategy. Apply moderate image, frame, media, and font hints.",
        "visual_first": "Use when visible content and rendering should take precedence; retain media preload behavior while lazy-loading offscreen images and frames.",
        "bandwidth_saver": "Use when save-data is enabled, the connection is slow, or page history/live signals show heavy transfers; limit eager media downloads.",
        "navigation_ready": "Use when the page is a content hub with likely same-origin destinations and bandwidth appears sufficient for browser prefetch hints.",
    }
    model_profile = {key: value for key, value in profile.items() if key != "dataset_path"}
    decision_input = {
        "page_context": model_profile,
        "supported_strategy_ids": list(STRATEGIES),
        "cautions": [
            "CSV measurements are historical observations, not causal proof.",
            "Do not infer that any strategy will produce a specific speed improvement.",
            "Cross-origin transfer sizes may be unavailable in browser signals.",
        ],
    }
    system = (
        "You select one supported browser-side page loading strategy using the supplied live signals and historical measurements. "
        "The CSV contains observations, not causal proof. Do not claim any strategy guarantees a speed improvement. "
        "Use the strategy criteria and explain the choice briefly. Return only the requested schema."
    )
    schema = {
        "type": "object",
        "properties": {
            "strategy": {"type": "string", "enum": list(STRATEGIES)},
            "reason": {"type": "string"},
        },
        "required": ["strategy", "reason"],
        "additionalProperties": False,
    }
    try:
        from groq import Groq

        client = Groq(api_key=api_key, timeout=45, max_retries=0)
        completion = client.chat.completions.create(
            model=model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps({"page_context": model_profile,
                                                            "strategy_criteria": criteria,
                                                            "cautions": decision_input["cautions"]}, ensure_ascii=False)},
            ],
            response_format={"type": "json_schema", "json_schema": {
                "name": "optimization_strategy", "strict": True, "schema": schema,
            }},
        )
    except Exception as exc:
        detail = str(exc)
        if api_key:
            detail = detail.replace(api_key, "[redacted]")
        raise RuntimeError(f"Groq chat completion request failed: {detail}") from exc
    try:
        content = completion.choices[0].message.content
        answer = json.loads(content)
        key = answer["strategy"]
        if key not in STRATEGIES:
            raise ValueError("unsupported strategy")
        reason = str(answer["reason"])[:700]
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("Groq did not return a valid supported strategy response.") from exc
    return {"strategy": key, "reason": reason, "model": model}
