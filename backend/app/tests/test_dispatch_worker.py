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


def test_batch_isolates_failures_and_still_processes_good_messages(monkeypatch):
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

    # Only the bad messages are reported for retry; the good one ran.
    assert result == {
        "batchItemFailures": [{"itemIdentifier": "2"}, {"itemIdentifier": "3"}]
    }
    assert service.calls == [{"offer_id": "ok", "job_id": "j", "attempt": 0}]
