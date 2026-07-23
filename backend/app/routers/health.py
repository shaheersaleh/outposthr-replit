from datetime import datetime, timezone

from fastapi import APIRouter, Request


router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def liveness():
    return {
        "data": {
            "status": "ok",
            "service": "outposthr-backend",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    }


@router.get("/ready")
async def readiness(request: Request):
    return {
        "data": {
            "status": "ready",
            "integrationMode": getattr(request.app.state, "integration_mode", "demo"),
            "databaseConnected": getattr(request.app.state, "db", None) is not None,
        }
    }
