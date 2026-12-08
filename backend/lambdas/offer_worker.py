"""SQS consumer for offer-expiry timers.

Every message is a *hint*: ``DispatchService.tick`` re-reads the offer and only
acts if it is still PENDING and past its deadline. That is why duplicate or late
deliveries are safe, and why ``batch_size=1`` with partial-batch failures is
enough - no ordering guarantee is required.

Wire it in CDK with:

    offer_timers.grant_consume_messages(worker_fn)
    worker_fn.add_event_source(
        SqsEventSource(offer_timers, batch_size=1, report_batch_item_failures=True)
    )
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.dispatch.runtime import get_service

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    service = get_service()
    failures: list[dict[str, str]] = []

    for record in event.get("Records", []):
        message_id = record.get("messageId", "")
        try:
            body = json.loads(record["body"])
            service.tick(
                offer_id=body["offer_id"],
                job_id=body["job_id"],
                attempt=int(body.get("attempt", 0)),
            )
        except Exception:  # noqa: BLE001 - one bad message must not poison the batch
            logger.exception("offer timer failed message_id=%s", message_id)
            failures.append({"itemIdentifier": message_id})

    return {"batchItemFailures": failures}
