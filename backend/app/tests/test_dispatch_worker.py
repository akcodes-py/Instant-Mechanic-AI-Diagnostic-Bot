"""The SQS timer worker must isolate failures per message."""
from __future__ import annotations

import json

import lambdas.offer_worker as worker


class FakeService:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def tick(self, offer_id: str, job_id: str, attempt: int) -> bool:
        if offer_id == "boom":
            raise RuntimeError("dynamo throttled")
        self.calls.append({"offer_id": offer_id, "job_id": job_id, "attempt": attempt})
        return True


def message(message_id: str, body) -> dict:
    return {"messageId": message_id, "body": body}


def test_good_messages_are_ticked(monkeypatch):
    service = FakeService()
    monkeypatch.setattr(worker, "get_service", lambda: service)

    result = worker.handler(
        {
            "Records": [
                message("1", json.dumps({"offer_id": "j-0", "job_id": "j", "attempt": 0})),
            ]
        }
    )

    assert result == {"batchItemFailures": []}
    assert service.calls == [{"offer_id": "j-0", "job_id": "j", "attempt": 0}]


def test_failures_are_reported_not_raised(monkeypatch):
    service = FakeService()
    monkeypatch.setattr(worker, "get_service", lambda: service)

    result = worker.handler(
        {
            "Records": [
                message("1", json.dumps({"offer_id": "ok", "job_id": "j", "attempt": 0})),
                message("2", json.dumps({"offer_id": "boom", "job_id": "j", "attempt": 1})),
                message("3", "not json"),
            ]
        }
    )

    assert result == {
        "batchItemFailures": [{"itemIdentifier": "2"}, {"itemIdentifier": "3"}]
    }
    # The good message still ran: one bad message does not poison the batch.
    assert len(service.calls) == 1
