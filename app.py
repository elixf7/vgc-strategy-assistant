"""Web API for the VGC Self-RAG system (DATA 790 Lab 11, Cloud Deployment Project, and Final Project).

Wraps the security-hardened Self-RAG from Milestone 2 in FastAPI so it can run in a
container. rag_system.py, security.py, and secure_rag.py are imported, not changed.
Endpoint names follow the course cloud starter.

Endpoints:
  GET  /         which version, revision, and replica answered (free)
  GET  /healthz  is the container up (free, used by health probes)
  POST /ask      answer a VGC strategy question (costs tokens, needs the X-API-Key header)
  GET  /stats    request counts, tokens, latency, and cost for this replica (monitoring, free)
"""

# imports
import json
import os
import socket
import time

from fastapi import FastAPI, Header, HTTPException
from langchain_community.callbacks import get_openai_callback
from openai import BadRequestError
from pydantic import BaseModel

import rag_system as rag
import secure_rag
import security as sec
from cost import ResponseCache

# Lab 10 found 1200 character chunks scored best, so the deployed version uses them
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 120

# Settings come from environment variables so the same image can run with different configs
APP_API_KEY = os.getenv("APP_API_KEY")  # when set, /ask needs this key so strangers can't spend my quota
OWNER = os.getenv("OWNER", "unknown")
APP_VERSION = os.getenv("APP_VERSION", "dev")  # release label, so logs can be compared by version
# Azure Container Apps fills these in; locally they fall back to the container hostname
REVISION = os.getenv("CONTAINER_APP_REVISION", "local")
REPLICA = os.getenv("CONTAINER_APP_REPLICA_NAME", socket.gethostname())
# Final project cost optimization: answer repeated questions from the cache (on unless set to "false")
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "true").lower() == "true"

GATEWAY_BLOCK = "[blocked by the gateway content filter]"
PRICE = rag.PRICE_PER_1K[rag.CHAT_MODEL]

# Build the vector store once when the container starts, not on every request
start = time.perf_counter()
chunks = rag.chunk_documents(rag.load_documents(), CHUNK_SIZE, CHUNK_OVERLAP)
vectorstore = rag.build_vectorstore(chunks, "vgc-api")
print(json.dumps({"event": "startup", "version": APP_VERSION, "replica": REPLICA, "chunks": len(chunks),
                  "index_seconds": round(time.perf_counter() - start, 2)}), flush=True)

cache = ResponseCache()

# Running totals for the /stats endpoint (each replica keeps its own)
stats = {"requests": 0, "errors": 0, "blocked": 0, "refused": 0, "cache_hits": 0, "total_seconds": 0.0,
         "total_cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0}

app = FastAPI(title="VGC Strategy RAG API")


class Question(BaseModel):
    """The request body for /ask."""
    question: str


@app.get("/")
def root():
    """Who owns this deployment and which copy answered."""
    return {"app": "vgc-rag", "owner": OWNER, "version": APP_VERSION, "revision": REVISION, "replica": REPLICA}


@app.get("/healthz")
def healthz():
    """Health check: the cloud platform calls this to know the container is alive."""
    return {"status": "ok"}


@app.post("/ask")
def ask(body: Question, x_api_key: str = Header(default=None)):
    """Answer one question with the defended Self-RAG pipeline."""
    # Access control: /ask spends gateway tokens, so it needs the app key
    if APP_API_KEY and x_api_key != APP_API_KEY:
        raise HTTPException(status_code=401, detail="Missing or wrong X-API-Key header")

    stats["requests"] += 1
    start = time.perf_counter()

    # Cost optimization: a repeated or reworded question is answered from the cache with no model calls
    cached, cache_status, vector = cache.get(body.question) if CACHE_ENABLED else (None, "off", None)
    if cached:
        result = cached
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}
        stats["cache_hits"] += 1
    else:
        try:
            # get_openai_callback counts the tokens and model calls of every chat call inside (LLM metrics)
            with get_openai_callback() as cb:
                result = secure_rag.secure_self_rag(body.question, vectorstore, defended=True)
        except BadRequestError as e:
            # The gateway's own content filter answers with a 400; record it as a block, not a crash
            if not sec.is_gateway_block(e):
                stats["errors"] += 1
                print(json.dumps({"event": "error", "version": APP_VERSION, "replica": REPLICA,
                                  "error": type(e).__name__}), flush=True)
                raise HTTPException(status_code=502, detail="The model call failed")
            result = {"answer": GATEWAY_BLOCK, "docs": [], "caught_by": "gateway"}
        except Exception as e:
            # Error handling: log the failure for monitoring and return a clean 502 instead of crashing
            stats["errors"] += 1
            print(json.dumps({"event": "error", "version": APP_VERSION, "replica": REPLICA,
                              "error": type(e).__name__}), flush=True)
            raise HTTPException(status_code=502, detail="The model call failed")
        usage = {"prompt_tokens": cb.prompt_tokens, "completion_tokens": cb.completion_tokens,
                 "llm_calls": cb.successful_requests}

    seconds = time.perf_counter() - start
    # Input and output tokens are priced differently
    cost = usage["prompt_tokens"] / 1000 * PRICE["input"] + usage["completion_tokens"] / 1000 * PRICE["output"]
    # A request is blocked if a security layer or the gateway stopped it, refused if Self-RAG said "I don't know"
    blocked = result["answer"] in (secure_rag.BLOCK_MESSAGE, GATEWAY_BLOCK, sec.BLOCKED_OUTPUT)
    refused = result["answer"] == rag.REFUSAL

    # Only real answers that passed every security layer are cached
    if CACHE_ENABLED and not cached and not blocked and not refused:
        cache.put(body.question, vector, result)

    stats["total_seconds"] += seconds
    stats["total_cost"] += cost
    stats["prompt_tokens"] += usage["prompt_tokens"]
    stats["completion_tokens"] += usage["completion_tokens"]
    stats["blocked"] += blocked
    stats["refused"] += refused

    # Monitoring: one JSON log line per request with LLM metrics (no question text or keys), sent to Log Analytics
    print(json.dumps({"event": "ask", "version": APP_VERSION, "revision": REVISION, "replica": REPLICA,
                      "seconds": round(seconds, 2), "cost_usd": cost,
                      "prompt_tokens": usage["prompt_tokens"], "completion_tokens": usage["completion_tokens"],
                      "llm_calls": usage["llm_calls"], "cache": cache_status, "caught_by": result["caught_by"],
                      "refused": refused, "blocked": blocked}), flush=True)

    return {
        "answer": result["answer"],
        # set() drops duplicates when two chunks came from the same guide
        "sources": sorted(set(doc.metadata["source"] for doc in result["docs"])),
        "caught_by": result["caught_by"],
        "seconds": round(seconds, 2),
        "cost_usd": cost,
        "usage": usage,
        "cache": cache_status,
        "version": APP_VERSION,
        "revision": REVISION,
        "replica": REPLICA,
    }


@app.get("/stats")
def get_stats():
    """Monitoring: summary numbers for this replica since it started."""
    answered = stats["requests"] - stats["errors"]
    return {
        "version": APP_VERSION,
        "replica": REPLICA,
        "requests": stats["requests"],
        "errors": stats["errors"],
        "blocked": stats["blocked"],
        "refused": stats["refused"],
        "cache_hits": stats["cache_hits"],
        "avg_seconds": stats["total_seconds"] / answered if answered else 0,
        "prompt_tokens": stats["prompt_tokens"],
        "completion_tokens": stats["completion_tokens"],
        "total_cost_usd": stats["total_cost"],
    }
