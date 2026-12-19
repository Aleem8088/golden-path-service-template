"""Liveness, readiness and metrics endpoints.

/healthz  answers "is the process able to serve HTTP at all?" It never checks
          dependencies: restarting a pod because the database is down only
          adds a restart storm to the outage.
/readyz   answers "should this pod receive traffic right now?" It runs every
          registered dependency check with a timeout.
/metrics  Prometheus exposition.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from starlette.datastructures import State

from .metrics import render_latest

logger = logging.getLogger(__name__)

ReadinessCheck = Callable[[], Awaitable[None]]

router = APIRouter(include_in_schema=False)


def register_readiness_check(state: State, name: str, check: ReadinessCheck) -> None:
    """Register a dependency check on ``app.state``. The check must raise on failure."""
    if not hasattr(state, "readiness_checks"):
        state.readiness_checks = {}
    state.readiness_checks[name] = check


async def _run_check(name: str, check: ReadinessCheck, limit_s: float) -> tuple[str, str]:
    try:
        await asyncio.wait_for(check(), timeout=limit_s)
    except TimeoutError:
        logger.warning("readiness check timed out", extra={"check": name, "limit_s": limit_s})
        return name, "timeout"
    except Exception as exc:  # noqa: BLE001 - any failure means not ready
        logger.warning("readiness check failed", extra={"check": name, "error": repr(exc)})
        return name, "failing"
    return name, "ok"


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    checks: dict[str, ReadinessCheck] = getattr(request.app.state, "readiness_checks", {})
    limit_s: float = request.app.state.settings.readiness_timeout_seconds
    results = dict(
        await asyncio.gather(*(_run_check(name, check, limit_s) for name, check in checks.items()))
    )
    ready = all(result == "ok" for result in results.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "checks": results},
    )


@router.get("/metrics")
async def metrics() -> Response:
    payload, content_type = render_latest()
    return Response(content=payload, media_type=content_type)
