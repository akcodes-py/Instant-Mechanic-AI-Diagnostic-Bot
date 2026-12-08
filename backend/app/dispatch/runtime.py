"""Process-wide wiring of store + scheduler + notifier into one service."""
from __future__ import annotations

from app.dispatch.cascade import CascadeConfig, DispatchService
from app.dispatch.notify import create_notifier, reset_notifier
from app.dispatch.scheduler import create_scheduler, reset_scheduler
from app.dispatch.store import create_store, reset_store

_SERVICE: DispatchService | None = None


def get_service() -> DispatchService:
    from app.config import settings

    global _SERVICE
    if _SERVICE is None:
        _SERVICE = DispatchService(
            store=create_store(),
            scheduler=create_scheduler(),
            notifier=create_notifier(),
            config=CascadeConfig(
                offer_ttl_seconds=settings.DISPATCH_OFFER_TTL_SECONDS,
                max_candidates=settings.DISPATCH_MAX_CANDIDATES,
            ),
        )
    return _SERVICE


def reset_service() -> None:
    """Test hook: rebuild every collaborator (also clears the in-memory store)."""
    global _SERVICE
    _SERVICE = None
    reset_store()
    reset_scheduler()
    reset_notifier()
