"""Offer-expiry timers.

A 45-second deadline cannot rely on DynamoDB TTL (deletion is best-effort and
may lag by hours), so the cascade schedules an explicit delayed message and the
worker treats it as a *hint*: it re-reads state before acting, which is why
duplicate or late deliveries are harmless.
"""
from __future__ import annotations

import json
import logging
from typing import Protocol

logger = logging.getLogger(__name__)

try:
    import boto3
except ImportError:  # pragma: no cover
    boto3 = None


class TimerScheduler(Protocol):
    def schedule(
        self, offer_id: str, job_id: str, attempt: int, delay_seconds: int
    ) -> None: ...


class InMemoryScheduler:
    """Collects timers for tests. ``fire_due`` plays them back on demand."""

    def __init__(self) -> None:
        self.pending: list[dict] = []

    def schedule(
        self, offer_id: str, job_id: str, attempt: int, delay_seconds: int
    ) -> None:
        self.pending.append(
            {
                "offer_id": offer_id,
                "job_id": job_id,
                "attempt": int(attempt),
                "delay_seconds": int(delay_seconds),
            }
        )

    def fire_due(self) -> list[dict]:
        due, self.pending = self.pending, []
        return due


class SqsScheduler:
    def __init__(self, queue_url: str, region: str | None = None, client=None) -> None:
        if client is None:
            if boto3 is None:  # pragma: no cover
                raise RuntimeError("boto3 is required for SQS offer timers")
            client = boto3.client("sqs", region_name=region)
        self._sqs = client
        self.queue_url = queue_url

    def schedule(
        self, offer_id: str, job_id: str, attempt: int, delay_seconds: int
    ) -> None:
        # SQS DelaySeconds accepts 0-900; the offer TTL is validated to fit.
        self._sqs.send_message(
            QueueUrl=self.queue_url,
            MessageBody=json.dumps(
                {"offer_id": offer_id, "job_id": job_id, "attempt": int(attempt)}
            ),
            DelaySeconds=max(0, min(int(delay_seconds), 900)),
        )


_SCHEDULER: TimerScheduler | None = None


def create_scheduler() -> TimerScheduler:
    from app.config import settings

    global _SCHEDULER
    if _SCHEDULER is not None:
        return _SCHEDULER

    if settings.DISPATCH_BACKEND.lower() == "dynamodb" and settings.OFFER_TIMER_QUEUE_URL:
        _SCHEDULER = SqsScheduler(
            queue_url=settings.OFFER_TIMER_QUEUE_URL, region=settings.AWS_REGION
        )
    else:
        _SCHEDULER = InMemoryScheduler()
    return _SCHEDULER


def reset_scheduler() -> None:
    global _SCHEDULER
    _SCHEDULER = None
