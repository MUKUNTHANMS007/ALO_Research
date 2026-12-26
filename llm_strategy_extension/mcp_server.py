"""MCP stdio server exposing the dataset context and strategy catalog to MCP clients.

Install this folder's requirements and run `python mcp_server.py` from this directory.
"""
from advisor import profile_for, strategies

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:
    raise SystemExit("MCP SDK is missing. Install this folder's requirements.txt first.") from exc

mcp = FastMCP("ALO page strategy context")


@mcp.tool()
def get_page_history(url: str, live_browser_signals: dict | None = None) -> dict:
    """Get median historical page features for a URL's domain from page_runs_clean.csv, plus optional live signals."""
    return profile_for(url, live_browser_signals)


@mcp.tool()
def list_optimization_strategies() -> list[dict]:
    """List the browser-side strategies the extension can apply, including their action descriptions."""
    return strategies()


if __name__ == "__main__":
    mcp.run(transport="stdio")
