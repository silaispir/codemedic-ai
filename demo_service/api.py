import logging
import os
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from demo_service.pricing import unit_price_cents

logger = logging.getLogger("demo.telemetry")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
        app.state.client = client
        yield


app = FastAPI(title="Quote Service", lifespan=lifespan)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/quote")
async def quote(
    request: Request, quantity: int = Query(2, ge=0, le=1000),
    total_cents: int = Query(1299, ge=0, le=10_000_000),
):
    trace_id = uuid4().hex
    started = time.perf_counter()
    logs = []
    try:
        body = {"unit_price_cents": unit_price_cents(total_cents, quantity)}
        status = 200
    except ZeroDivisionError:
        status = 500
        body = {"code": "QUOTE_DIVIDE_BY_ZERO"}
        logs.append({"level": "error", "code": body["code"], "message": "Quote quantity was zero."})
    except ValueError:
        status = 422
        body = {"code": "INVALID_QUANTITY"}
        logs.append({"level": "warning", "code": body["code"], "message": "Quote quantity must be positive."})

    target = os.environ.get("CODEMEDIC_URL")
    telemetry_state = "disabled"
    if target:
        try:
            response = await request.app.state.client.post(
                f"{target}/api/telemetry",
                headers={"X-Ingest-Key": os.getenv("CODEMEDIC_INGEST_KEY", "local-demo-ingest")},
                json={"service": "quote-service", "route": "/quote", "release": "demo-1",
                      "trace_id": trace_id, "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                      "status_code": status, "logs": logs},
            )
            response.raise_for_status()
            telemetry_state = "accepted"
        except httpx.HTTPError:
            telemetry_state = "unavailable"
            logger.warning("Telemetry unavailable for trace %s", trace_id)
    return JSONResponse(body, status, headers={"X-Trace-ID": trace_id, "X-Telemetry": telemetry_state})
