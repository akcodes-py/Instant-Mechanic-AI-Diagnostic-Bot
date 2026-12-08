"""DynamoDB + SQS behaviour, exercised against moto (no AWS account needed).

These tests exist because the production store is the one that can silently
break: the in-memory store cannot prove that a conditional expression is
correct. Skipped automatically if moto is not installed.
"""
from __future__ import annotations

import json

import boto3
import pytest

from app.dispatch import types as t
from app.dispatch.cascade import CascadeConfig, Conflict, DispatchService
from app.dispatch.notify import LoggingNotifier
from app.dispatch.scheduler import InMemoryScheduler, SqsScheduler
from app.dispatch.security import make_offer_token
from app.dispatch.store import DynamoDBStore

moto = pytest.importorskip("moto")
from moto import mock_aws  # noqa: E402

REGION = "ap-south-1"
SKILL = "flat_tyre"


def _create_tables(client) -> None:
    client.create_table(
        TableName="jobs",
        KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "job_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    client.create_table(
        TableName="mechanics",
        KeySchema=[{"AttributeName": "mechanic_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "mechanic_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    client.create_table(
        TableName="offers",
        KeySchema=[{"AttributeName": "offer_id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "offer_id", "AttributeType": "S"},
            {"AttributeName": "mechanic_id", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "N"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "mechanic_id-created_at",
                "KeySchema": [
                    {"AttributeName": "mechanic_id", "KeyType": "HASH"},
                    {"AttributeName": "created_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@pytest.fixture()
def ddb_client():
    with mock_aws():
        client = boto3.client("dynamodb", region_name=REGION)
        _create_tables(client)
        yield client


def _store(client) -> DynamoDBStore:
    return DynamoDBStore("jobs", "offers", "mechanics", region=REGION, client=client)


def _service(client):
    store = _store(client)
    scheduler = InMemoryScheduler()
    service = DispatchService(
        store=store,
        scheduler=scheduler,
        notifier=LoggingNotifier(),
        config=CascadeConfig(offer_ttl_seconds=45, max_candidates=3),
    )
    return service, store, scheduler


def _presence(store, mechanic_id: str, lat: float = 28.4595) -> None:
    store.upsert_mechanic(
        {
            "mechanic_id": mechanic_id,
            "skill": SKILL,
            "lat": lat,
            "lng": 77.0266,
            "online": True,
            "rating": 4.5,
        }
    )


def test_full_flow_against_real_conditional_writes(ddb_client):
    service, store, _ = _service(ddb_client)
    _presence(store, "m1")

    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4595, lng=77.0266)
    job, offer = service.request(job["job_id"])
    assert offer["mechanic_id"] == "m1"

    token = make_offer_token(offer["offer_id"], "m1", offer["expires_at"])
    accepted = service.accept(offer["offer_id"], "m1", token)

    assert accepted["status"] == t.JOB_ACCEPTED
    assert accepted["accepted_by"] == "m1"


def test_claim_is_atomic_across_two_offers(ddb_client):
    service, store, _ = _service(ddb_client)
    _presence(store, "m1")
    _presence(store, "m2", lat=28.4700)

    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4595, lng=77.0266)
    job, first = service.request(job["job_id"])

    second = {
        "offer_id": t.offer_id_for(job["job_id"], 9),
        "job_id": job["job_id"],
        "mechanic_id": "m2",
        "attempt": 9,
        "status": t.OFFER_PENDING,
        "created_at": first["created_at"],
        "expires_at": first["expires_at"],
    }
    assert store.create_offer_if_absent(second) is True
    # Duplicate creation is refused by the condition expression.
    assert store.create_offer_if_absent(second) is False

    service.accept(first["offer_id"], "m1", make_offer_token(first["offer_id"], "m1", first["expires_at"]))

    with pytest.raises(Conflict) as excinfo:
        service.accept(
            second["offer_id"], "m2",
            make_offer_token(second["offer_id"], "m2", second["expires_at"]),
        )
    assert excinfo.value.reason == "taken"
    assert store.get_offer(second["offer_id"])["status"] == t.OFFER_VOIDED


def test_expired_offer_cannot_be_accepted(ddb_client):
    service, store, _ = _service(ddb_client)
    _presence(store, "m1")
    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4, lng=77.0)
    _, offer = service.request(job["job_id"])

    # Move the deadline into the past, then try to accept.
    boto3.resource("dynamodb", region_name=REGION).Table("offers").update_item(
        Key={"offer_id": offer["offer_id"]},
        UpdateExpression="SET expires_at = :past",
        ExpressionAttributeValues={":past": 1},
    )

    with pytest.raises(Conflict) as excinfo:
        service.accept(
            offer["offer_id"], "m1",
            # The token is bound to the (now past) deadline.
            make_offer_token(offer["offer_id"], "m1", 1),
        )
    assert excinfo.value.reason == "expired"


def test_mechanic_offer_index(ddb_client):
    service, store, _ = _service(ddb_client)
    _presence(store, "m1")
    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4, lng=77.0)
    service.request(job["job_id"])

    offers = store.list_mechanic_offers("m1")
    assert len(offers) == 1
    assert offers[0]["status"] == t.OFFER_PENDING
    assert store.list_mechanic_offers("nobody") == []


@mock_aws
def test_sqs_scheduler_sends_a_delayed_timer():
    sqs = boto3.client("sqs", region_name=REGION)
    url = sqs.create_queue(QueueName="timers")["QueueUrl"]

    SqsScheduler(queue_url=url, region=REGION).schedule("job-0", "job", 0, 45)

    # A delayed message is not visible immediately, so replace the delay to
    # inspect the body without waiting a real minute.
    SqsScheduler(queue_url=url, region=REGION, client=sqs).schedule("job-1", "job", 1, 0)
    messages = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10).get("Messages", [])
    bodies = [json.loads(m["Body"]) for m in messages]

    assert {"offer_id": "job-1", "job_id": "job", "attempt": 1} in bodies
