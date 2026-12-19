"""Business endpoints live here. /api/v1/info is the first one: it lets a
deploy pipeline or a human confirm which build is serving traffic."""

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1", tags=["api"])


class ServiceInfo(BaseModel):
    service: str
    version: str
    environment: str


@router.get("/info")
async def info(request: Request) -> ServiceInfo:
    settings = request.app.state.settings
    return ServiceInfo(
        service=settings.service_name,
        version=settings.version,
        environment=settings.environment,
    )
