"""Read-only bridge to the private VM2 projection. Never forward arbitrary URLs."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.security import require_orchestrator

router = APIRouter(
    prefix="/v1/mission-control/hosted",
    tags=["mission-control"],
    dependencies=[Depends(require_orchestrator)],
)


async def _read(path: str, params: dict) -> Response:
    transport = httpx.AsyncHTTPTransport(uds="/run/mission-control/mission.sock")
    try:
        async with httpx.AsyncClient(transport=transport, timeout=35) as client:
            result = await client.get("http://localhost" + path, params=params)
            result.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "VM2 projection unavailable") from exc
    return Response(
        result.content,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/summary")
async def summary():
    return await _read("/api/hosted/summary", {})


@router.get("/dashboard")
async def dashboard(
    since: str | None = Query(None, max_length=64), refresh: bool = False
):
    return await _read(
        "/api/dashboard",
        {"since": since} if since and not refresh else {"refresh": refresh},
    )
