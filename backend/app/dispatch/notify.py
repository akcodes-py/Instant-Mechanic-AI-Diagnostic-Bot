"""Mechanic notifications.

Phase 3 ships the logging notifier (safe default, no credentials) and an SNS
implementation for SMS/push. The message body deliberately carries no phone
number and no exact address - both appear only after acceptance (Phase 4 adds
masked calling).
"""
from __future__ import annotations

import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)

try:
    import boto3
except ImportError:  # pragma: no cover
    boto3 = None


class Notifier(Protocol):
    def offer_created(self, offer: dict[str, Any], job: dict[str, Any]) -> None: ...

    def job_finished(self, job: dict[str, Any], reason: str) -> None: ...


class LoggingNotifier:
    """Default in dev/test: proves the cascade ran without sending anything."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def offer_created(self, offer: dict[str, Any], job: dict[str, Any]) -> None:
        self.sent.append(
            {
                "kind": "offer",
                "offer_id": offer["offer_id"],
                "job_id": job["job_id"],
                "mechanic_id": offer["mechanic_id"],
                "expires_at": offer["expires_at"],
            }
        )
        logger.info(
            "offer dispatched job=%s mechanic=%s expires_at=%s",
            job["job_id"],
            offer["mechanic_id"],
            offer["expires_at"],
        )

    def job_finished(self, job: dict[str, Any], reason: str) -> None:
        self.sent.append({"kind": "job", "job_id": job["job_id"], "reason": reason})
        logger.info("job %s finished: %s", job["job_id"], reason)


class SnsNotifier:
    """Publishes to one SNS topic; subscriptions decide SMS vs mobile push."""

    def __init__(self, topic_arn: str, region: str | None = None, client=None) -> None:
        if client is None:
            if boto3 is None:  # pragma: no cover
                raise RuntimeError("boto3 is required for SNS notifications")
            client = boto3.client("sns", region_name=region)
        self._sns = client
        self.topic_arn = topic_arn

    def _publish(self, payload: dict[str, Any]) -> None:
        import json

        self._sns.publish(
            TopicArn=self.topic_arn,
            Message=json.dumps(payload),
            MessageAttributes={
                "kind": {"DataType": "String", "StringValue": str(payload["kind"])}
            },
        )

    def offer_created(self, offer: dict[str, Any], job: dict[str, Any]) -> None:
        self._publish(
            {
                "kind": "offer",
                "offer_id": offer["offer_id"],
                "job_id": job["job_id"],
                "mechanic_id": offer["mechanic_id"],
                "skill": job.get("skill"),
                "expires_at": offer["expires_at"],
                # No coordinates, no phone numbers until acceptance.
            }
        )

    def job_finished(self, job: dict[str, Any], reason: str) -> None:
        self._publish(
            {"kind": "job", "job_id": job["job_id"], "reason": reason, "status": job.get("status")}
        )


_NOTIFIER: Notifier | None = None


def create_notifier() -> Notifier:
    from app.config import settings

    global _NOTIFIER
    if _NOTIFIER is not None:
        return _NOTIFIER

    if settings.DISPATCH_BACKEND.lower() == "dynamodb" and settings.DISPATCH_SNS_TOPIC_ARN:
        _NOTIFIER = SnsNotifier(
            topic_arn=settings.DISPATCH_SNS_TOPIC_ARN, region=settings.AWS_REGION
        )
    else:
        _NOTIFIER = LoggingNotifier()
    return _NOTIFIER


def reset_notifier() -> None:
    global _NOTIFIER
    _NOTIFIER = None
