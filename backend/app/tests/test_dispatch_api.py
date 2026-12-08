"""Phase 3 API contract tests. AWS-free: the in-memory store backs the routes.

One test per behaviour. Accept/decline/race invariants live in
``test_dispatch_cascade.py``; this file only proves the HTTP shape, the signed
token handling, and honest rejections.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from app.dispatch.runtime import reset_service


@pytest_asyncio.fixture(autouse=True)
async def fresh_dispatch():
    reset_service()
    yield
    reset_service()


async def add_presence(client, mechanic_id: str, *, skill="flat_tyre", lat=28.4595, lng=77.0266):
    response = await client.post(
        "/api/mechanics/presence/",
        json={
            "mechanic_id": mechanic_id,
            "skill": skill,
            "lat": lat,
            "lng": lng,
            "online": True,
            "rating": 4.6,
            "phone": "+919999999999",
        },
    )
    assert response.status_code == 200, response.text
    # Presence must not echo the phone number back.
    assert "phone" not in response.json()
    return response


async def create_and_request(client):
    created = await client.post(
        "/api/jobs/",
        json={"session_id": "session-1", "skill": "flat_tyre", "lat": 28.4595, "lng": 77.0266},
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["job_id"]
    started = await client.post(f"/api/jobs/{job_id}/request/")
    assert started.status_code == 200, started.text
    return job_id, started.json()


async def pending_offer(client, mechanic_id: str) -> dict:
    offers = await client.get(f"/api/mechanic/{mechanic_id}/offers/")
    assert offers.status_code == 200
    return offers.json()["offers"][0]


@pytest.mark.asyncio
async def test_full_accept_flow(client):
    await add_presence(client, "m1")
    job_id, body = await create_and_request(client)

    assert body["status"] == "OFFERED"
    assert body["offer"]["mechanic_id"] == "m1"
    # The driver must never receive the mechanic's accept token.
    assert "token" not in body["offer"]

    offer = await pending_offer(client, "m1")
    assert offer["token"]

    accepted = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        json={"mechanic_id": "m1", "token": offer["token"]},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["job"]["status"] == "ACCEPTED"
    assert accepted.json()["job"]["accepted_by"] == "m1"

    detail = await client.get(f"/api/jobs/{job_id}/")
    assert detail.json()["status"] == "ACCEPTED"


@pytest.mark.asyncio
async def test_deep_link_query_accept_works(client):
    """SMS links carry mechanic_id + token as query params, not a JSON body."""
    await add_presence(client, "m1")
    await create_and_request(client)
    offer = await pending_offer(client, "m1")

    accepted = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        params={"mechanic_id": "m1", "token": offer["token"]},
    )
    assert accepted.status_code == 200, accepted.text


@pytest.mark.asyncio
async def test_forged_token_and_wrong_mechanic_are_rejected(client):
    await add_presence(client, "m1")
    await add_presence(client, "m2", lat=28.4700)
    await create_and_request(client)
    offer = await pending_offer(client, "m1")

    forged = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        json={"mechanic_id": "m1", "token": "forged"},
    )
    assert forged.status_code == 403

    wrong = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        json={"mechanic_id": "m2", "token": offer["token"]},
    )
    assert wrong.status_code == 403


@pytest.mark.asyncio
async def test_rejections_and_no_mechanic_are_honest(client):
    # Unknown job.
    assert (await client.get("/api/jobs/does-not-exist/")).status_code == 404

    # Validation: field-keyed 400s.
    bad_skill = await client.post(
        "/api/jobs/", json={"skill": "invalid_skill", "lat": 28.4, "lng": 77.0}
    )
    assert bad_skill.status_code == 400
    assert "skill" in bad_skill.json()

    bad_coords = await client.post(
        "/api/jobs/", json={"skill": "flat_tyre", "lat": 999, "lng": 77.0}
    )
    assert bad_coords.status_code == 400

    # Nobody online: honest terminal status, no fabricated match.
    _, body = await create_and_request(client)
    assert body["status"] == "NO_MECHANIC_FOUND"
    assert body["offer"] is None
