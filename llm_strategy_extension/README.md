# ALO LLM Strategy Advisor

An independent Manifest V3 Chrome extension and local Python service. It uses `page_runs_clean.csv` as historical domain context, requests a supported loading-strategy choice from a configurable LLM, and lets the user choose a strategy manually.

## How the parts fit together

- `content.js` runs at document start, reads the saved strategy, gathers browser-visible request/network signals, and applies supported DOM/resource hints.
- `background.js` requests an LLM strategy for each new page when automatic mode is enabled and delivers it to that page.
- `popup.html` and `popup.js` let the user request an LLM recommendation, select a strategy manually, and apply a choice to the current page.
- `server.py` is the local HTTP bridge for the extension. Its `/recommend` route sends page signals and CSV history to Groq's OpenAI-compatible Chat Completions API.
- `.codex/config.toml` registers Google's live Gemini API documentation MCP server for this project in Codex.
- `mcp_server.py` is a separate MCP stdio server. MCP clients can call `get_page_history` and `list_optimization_strategies` to inspect the same context and action catalog.

## Setup

From PowerShell, in this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set `GROQ_API_KEY` in `.env` to your Groq API key. `GROQ_MODEL` defaults to `openai/gpt-oss-20b`, which supports Groq strict JSON-schema output. The key stays in the local service and is not exposed to the extension. The local bridge uses Groq's official Python SDK and asks for a supported strategy plus a short rationale; this API response does not provide calibrated choice probabilities, so the popup does not show a confidence score.

Start the extension bridge:

```powershell
.\.venv\Scripts\python.exe server.py
```

Then open `chrome://extensions`, enable Developer mode, choose **Load unpacked**, and select the `chrome_extension` subfolder inside `llm_strategy_extension`. The popup reports whether the local bridge is reachable. Manual strategy selection and page hints work without an LLM; recommendations require the bridge and a working configured LLM.

## MCP setup

The MCP tools use stdio. Configure your MCP host to launch `python` with `mcp_server.py` as the script and use this folder as the working directory. The MCP SDK must be installed from this folder's `requirements.txt` first. The Chrome extension itself uses the local HTTP bridge; it cannot directly launch a stdio MCP server.

## Strategies supported by the extension

| Strategy | Browser-side hints |
| --- | --- |
| Balanced | Lazy-load eligible images and iframes, disable eager preload for non-autoplay media, preconnect Google Fonts if present |
| Visual first | Lazy-load eligible images and iframes; retain media preload behavior; preconnect Google Fonts if present |
| Bandwidth saver | Lazy-load eligible images and iframes, disable eager preload for non-autoplay media |
| Navigation ready | Balanced hints plus browser `prefetch` hints for up to 20 eligible same-origin links |

Groq chooses among these fixed actions; it cannot execute arbitrary code. In automatic mode, the extension requests a recommendation as a page opens, using the matching CSV history and the browser signals currently available. The first page may begin with the last saved choice while that API request runs. In manual mode the chosen strategy is saved for future pages. The user can change the selection and apply it to the current page.

## Dataset fields

The service aggregates per-domain medians from available `page_runs_clean.csv` columns: `page_load_time_ms`, `request_count`, `total_network_bytes`, resource-type byte counts, `dom_node_count`, `third_party_hosts`, `js_heap_used_mb`, `script_duration_ms`, and `layout_duration_ms`. It uses available live browser signals such as request counts, visible transfer bytes, resource types, `navigator.connection.effectiveType`, and `saveData`. Cross-origin transfer sizes can be hidden by browser policy, and a missing domain in the CSV yields zero matching history rows.

The recorded load times and model rationale are context only. This project does not claim that a recommendation causes faster loading; evaluate that with controlled measurements. Browser hints are best effort, may be ignored by the browser or website, and cannot alter server behavior or HTTP/3 priorities.
