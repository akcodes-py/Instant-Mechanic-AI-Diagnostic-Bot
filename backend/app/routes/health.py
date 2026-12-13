"""Health (liveness) and readiness endpoints."""
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health/")
async def health_check():
    return {"status": "ok", "service": "instant-mechanic-backend"}


@router.get("/health/ready/")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Ready only when the database answers. For load balancers / orchestrators."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        logger.warning("readiness check failed: database unreachable", exc_info=False)
        return JSONResponse(status_code=503, content={"status": "not_ready", "db": "unavailable"})
    return {"status": "ready", "db": "ok"}
