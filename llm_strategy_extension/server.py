"""Local HTTP bridge used by the Chrome extension; serves recommendations and MCP context tools."""
from __future__ import annotations

import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from advisor import STRATEGIES, history_frame, llm_recommendation, load_local_env, profile_for, strategies

logger = logging.getLogger("uvicorn.error")


def error_details(exc: Exception) -> str:
    """Include nested provider/network errors without allowing the API key into logs."""
    load_local_env()
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    details = []
    cause = exc
    depth = 0
    while cause is not None and depth < 5:
        message = str(cause)
        if api_key:
            message = message.replace(api_key, "[redacted]")
        details.append(f"{type(cause).__name__}: {message}")
        cause = cause.__cause__ or cause.__context__
        depth += 1
    return " <- ".join(details)


class RecommendIn(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    signals: dict = Field(default_factory=dict)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield


app = FastAPI(title="ALO LLM Strategy Advisor", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origin_regex=r"chrome-extension://[a-p]{32}", allow_methods=["GET", "POST"], allow_headers=["*"])


@app.get("/health")
def health():
    load_local_env()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    groq_configured = bool(groq_key and groq_key != "put_your_groq_api_key_here")
    return {"ok": True, "groq_configured": groq_configured,
            "history_rows": int(len(history_frame())), "strategies": list(STRATEGIES)}


@app.get("/strategies")
def get_strategies():
    return {"strategies": strategies()}


@app.post("/profile")
def get_profile(body: RecommendIn):
    return profile_for(body.url, body.signals)


@app.post("/recommend")
def recommend(body: RecommendIn):
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="Only HTTP(S) URLs are supported")
    context = profile_for(body.url, body.signals)
    try:
        result = llm_recommendation(context)
    except RuntimeError as exc:
        logger.error("POST /recommend failed: %s", error_details(exc))
        status = 503 if "not configured" in str(exc).lower() or "cannot reach" in str(exc).lower() else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {**result, "history_rows": context["history_rows"], "domain": context["domain"], "profile": context}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=8765, reload=False)
