"""Phase 3 API contract tests. AWS-free: the in-memory store backs the routes."""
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


@pytest.mark.asyncio
async def test_full_accept_flow(client):
    await add_presence(client, "m1")
    job_id, body = await create_and_request(client)

    assert body["status"] == "OFFERED"
    assert body["offer"]["mechanic_id"] == "m1"
    # The driver must never receive the mechanic's accept token.
    assert "token" not in body["offer"]

    offers = await client.get("/api/mechanic/m1/offers/")
    assert offers.status_code == 200
    offer = offers.json()["offers"][0]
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
    await add_presence(client, "m1")
    _, body = await create_and_request(client)
    offer = (await client.get("/api/mechanic/m1/offers/")).json()["offers"][0]

    accepted = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        params={"mechanic_id": "m1", "token": offer["token"]},
    )
    assert accepted.status_code == 200, accepted.text


@pytest.mark.asyncio
async def test_invalid_token_is_rejected(client):
    await add_presence(client, "m1")
    _, body = await create_and_request(client)
    offer = (await client.get("/api/mechanic/m1/offers/")).json()["offers"][0]

    rejected = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        json={"mechanic_id": "m1", "token": "forged"},
    )
    assert rejected.status_code == 403
    assert "error" in rejected.json()


@pytest.mark.asyncio
async def test_other_mechanic_cannot_accept(client):
    await add_presence(client, "m1")
    await add_presence(client, "m2", lat=28.4700)
    _, body = await create_and_request(client)
    offer = (await client.get("/api/mechanic/m1/offers/")).json()["offers"][0]

    rejected = await client.post(
        f"/api/offers/{offer['offer_id']}/accept/",
        json={"mechanic_id": "m2", "token": offer["token"]},
    )
    assert rejected.status_code == 403


@pytest.mark.asyncio
async def test_no_mechanics_returns_honest_status(client):
    job_id, body = await create_and_request(client)
    assert body["status"] == "NO_MECHANIC_FOUND"
    assert body["offer"] is None


@pytest.mark.asyncio
async def test_unknown_job_is_404(client):
    response = await client.get("/api/jobs/does-not-exist/")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_invalid_skill_rejected(client):
    response = await client.post(
        "/api/jobs/",
        json={"skill": "invalid_skill", "lat": 28.4, "lng": 77.0},
    )
    assert response.status_code == 400
    assert "skill" in response.json()


@pytest.mark.asyncio
async def test_out_of_range_coordinates_rejected(client):
    response = await client.post(
        "/api/jobs/",
        json={"skill": "flat_tyre", "lat": 999, "lng": 77.0},
    )
    assert response.status_code == 400
