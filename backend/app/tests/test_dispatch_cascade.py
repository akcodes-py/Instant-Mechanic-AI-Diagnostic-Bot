"""Phase 3 cascade tests. Pure in-memory: no AWS, no network, no sleeps."""
from __future__ import annotations

import pytest

from app.dispatch import types as t
from app.dispatch.cascade import (
    CascadeConfig,
    Conflict,
    DispatchService,
    Forbidden,
    NotFound,
)
from app.dispatch.notify import LoggingNotifier
from app.dispatch.scheduler import InMemoryScheduler
from app.dispatch.security import make_offer_token
from app.dispatch.store import InMemoryStore

SKILL = "flat_tyre"


class Clock:
    def __init__(self, start: int = 1_700_000_000) -> None:
        self.value = start

    def __call__(self) -> int:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += seconds


@pytest.fixture()
def env():
    store = InMemoryStore()
    scheduler = InMemoryScheduler()
    notifier = LoggingNotifier()
    clock = Clock()
    service = DispatchService(
        store=store,
        scheduler=scheduler,
        notifier=notifier,
        config=CascadeConfig(offer_ttl_seconds=45, max_candidates=3),
        clock=clock,
    )
    return service, store, scheduler, notifier, clock


def add_mechanic(store: InMemoryStore, mechanic_id: str, *, lat=28.4595, lng=77.0266, online=True):
    store.upsert_mechanic(
        {
            "mechanic_id": mechanic_id,
            "skill": SKILL,
            "lat": lat,
            "lng": lng,
            "online": online,
            "rating": 4.5,
        }
    )


def start(service: DispatchService) -> tuple[dict, dict]:
    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4595, lng=77.0266)
    job, offer = service.request(job["job_id"])
    assert offer is not None
    return job, offer


def token_for(offer: dict) -> str:
    return make_offer_token(offer["offer_id"], offer["mechanic_id"], offer["expires_at"])


# --------------------------------------------------------------------------- #
# happy path
# --------------------------------------------------------------------------- #
def test_request_creates_offer_and_schedules_timer(env):
    service, store, scheduler, notifier, _ = env
    add_mechanic(store, "m1")

    job, offer = start(service)

    assert job["status"] == t.JOB_OFFERED
    assert offer["status"] == t.OFFER_PENDING
    assert offer["mechanic_id"] == "m1"
    assert offer["expires_at"] - offer["created_at"] == 45
    assert len(scheduler.pending) == 1
    assert notifier.sent[0]["kind"] == "offer"


def test_request_is_idempotent(env):
    service, store, scheduler, _, _ = env
    add_mechanic(store, "m1")

    job, first = start(service)
    job2, second = service.request(job["job_id"])

    assert second["offer_id"] == first["offer_id"]
    assert len(scheduler.pending) == 1  # no second timer


def test_accept_wins_the_job(env):
    service, store, _, notifier, _ = env
    add_mechanic(store, "m1")
    _, offer = start(service)

    job = service.accept(offer["offer_id"], "m1", token_for(offer))

    assert job["status"] == t.JOB_ACCEPTED
    assert job["accepted_by"] == "m1"
    assert store.get_offer(offer["offer_id"])["status"] == t.OFFER_ACCEPTED
    assert notifier.sent[-1] == {"kind": "job", "job_id": job["job_id"], "reason": "accepted"}


def test_accept_is_idempotent(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    _, offer = start(service)

    first = service.accept(offer["offer_id"], "m1", token_for(offer))
    second = service.accept(offer["offer_id"], "m1", token_for(offer))

    assert first["job_id"] == second["job_id"]
    assert second["status"] == t.JOB_ACCEPTED


# --------------------------------------------------------------------------- #
# cascade
# --------------------------------------------------------------------------- #
def test_timer_advances_to_next_candidate(env):
    service, store, scheduler, notifier, clock = env
    add_mechanic(store, "m1")
    add_mechanic(store, "m2", lat=28.4610)

    job, first = start(service)
    clock.advance(46)
    assert service.tick(first["offer_id"], job["job_id"], 0) is True

    job = service.get_job(job["job_id"])
    assert job["next_index"] == 1
    assert job["current_offer_id"] == t.offer_id_for(job["job_id"], 1)
    assert store.get_offer(first["offer_id"])["status"] == t.OFFER_EXPIRED
    assert notifier.sent[-1]["mechanic_id"] == "m2"
    # Attempt 0's timer already fired; attempt 1 schedules the next one.
    assert scheduler.pending[-1]["attempt"] == 1


def test_duplicate_timer_is_a_noop(env):
    service, store, scheduler, _, clock = env
    add_mechanic(store, "m1")
    add_mechanic(store, "m2", lat=28.4610)

    job, first = start(service)
    clock.advance(46)
    assert service.tick(first["offer_id"], job["job_id"], 0) is True
    assert service.tick(first["offer_id"], job["job_id"], 0) is False

    assert service.get_job(job["job_id"])["next_index"] == 1
    assert scheduler.pending[-1]["attempt"] == 1
    assert len(scheduler.pending) == 2


def test_early_timer_does_nothing(env):
    service, store, _, _, clock = env
    add_mechanic(store, "m1")
    job, first = start(service)

    clock.advance(10)
    assert service.tick(first["offer_id"], job["job_id"], 0) is False
    assert service.get_job(job["job_id"])["next_index"] == 0


def test_stale_timer_cannot_advance_twice(env):
    service, store, _, _, clock = env
    add_mechanic(store, "m1")
    add_mechanic(store, "m2", lat=28.4610)
    add_mechanic(store, "m3", lat=28.4620)

    job, first = start(service)
    clock.advance(46)
    service.tick(first["offer_id"], job["job_id"], 0)
    # A late duplicate of attempt 0 arrives while attempt 1 is live.
    service.tick(first["offer_id"], job["job_id"], 0)

    assert service.get_job(job["job_id"])["next_index"] == 1


def test_decline_moves_on_immediately(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    add_mechanic(store, "m2", lat=28.4610)

    job, first = start(service)
    job = service.decline(first["offer_id"], "m1", token_for(first))

    assert job["next_index"] == 1
    assert store.get_offer(first["offer_id"])["status"] == t.OFFER_DECLINED
    assert job["current_offer_id"] == t.offer_id_for(job["job_id"], 1)


def test_no_mechanics_is_reported_honestly(env):
    service, _, _, notifier, _ = env
    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4, lng=77.0)
    job, offer = service.request(job["job_id"])

    assert offer is None
    assert job["status"] == t.JOB_NO_MECHANIC
    assert notifier.sent[-1]["reason"] == "no_mechanic"


def test_candidates_exhausted(env):
    service, store, _, notifier, clock = env
    add_mechanic(store, "m1")

    job, first = start(service)
    clock.advance(46)
    service.tick(first["offer_id"], job["job_id"], 0)

    job = service.get_job(job["job_id"])
    assert job["status"] == t.JOB_NO_MECHANIC
    assert notifier.sent[-1]["reason"] == "candidates_exhausted"


# --------------------------------------------------------------------------- #
# authorisation and races
# --------------------------------------------------------------------------- #
def test_wrong_mechanic_is_forbidden(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    _, offer = start(service)

    with pytest.raises(Forbidden):
        service.accept(offer["offer_id"], "m2", token_for(offer))


def test_bad_token_is_forbidden(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    _, offer = start(service)

    with pytest.raises(Forbidden):
        service.accept(offer["offer_id"], "m1", "not-a-token")
    with pytest.raises(Forbidden):
        service.accept(offer["offer_id"], "m1", None)


def test_unknown_offer_is_not_found(env):
    service, _, _, _, _ = env
    with pytest.raises(NotFound):
        service.accept("nope#0", "m1", "x")


def test_expired_accept_is_rejected_and_advances(env):
    service, store, _, _, clock = env
    add_mechanic(store, "m1")
    add_mechanic(store, "m2", lat=28.4610)
    job, first = start(service)

    clock.advance(46)
    with pytest.raises(Conflict) as excinfo:
        service.accept(first["offer_id"], "m1", token_for(first))

    assert excinfo.value.reason == "expired"
    assert service.get_job(job["job_id"])["next_index"] == 1


def test_only_one_mechanic_can_claim_the_job(env):
    """Two live offers race for the same job: exactly one claim wins."""
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    job, first = start(service)

    # Force a second live offer for the same job, as if two rings overlapped.
    second = {
        "offer_id": t.offer_id_for(job["job_id"], 9),
        "job_id": job["job_id"],
        "mechanic_id": "m2",
        "attempt": 9,
        "status": t.OFFER_PENDING,
        "created_at": first["created_at"],
        "expires_at": first["expires_at"],
    }
    store.create_offer_if_absent(second)

    won = service.accept(first["offer_id"], "m1", token_for(first))
    assert won["accepted_by"] == "m1"

    with pytest.raises(Conflict) as excinfo:
        service.accept(second["offer_id"], "m2", token_for(second))
    assert excinfo.value.reason == "taken"
    # The losing offer is released, not left looking pending.
    assert store.get_offer(second["offer_id"])["status"] == t.OFFER_VOIDED


def test_job_cannot_be_dispatched_twice_after_acceptance(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1")
    job, offer = start(service)
    service.accept(offer["offer_id"], "m1", token_for(offer))

    with pytest.raises(Conflict):
        service.request(job["job_id"])


def test_offline_and_wrong_skill_mechanics_are_not_candidates(env):
    service, store, _, _, _ = env
    add_mechanic(store, "m1", online=False)
    store.upsert_mechanic(
        {"mechanic_id": "m2", "skill": "battery_jumpstart", "lat": 28.4, "lng": 77.0, "online": True, "rating": 5}
    )

    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4, lng=77.0)
    job, offer = service.request(job["job_id"])

    assert offer is None
    assert job["status"] == t.JOB_NO_MECHANIC


def test_candidates_are_nearest_first(env):
    service, store, _, _, _ = env
    add_mechanic(store, "far", lat=28.5200)
    add_mechanic(store, "near", lat=28.4600)

    job = service.create_job(session_id="s1", skill=SKILL, lat=28.4595, lng=77.0266)
    job, offer = service.request(job["job_id"])

    assert job["candidates"][0] == "near"
    assert offer["mechanic_id"] == "near"


def test_config_rejects_unsafe_ttl():
    with pytest.raises(ValueError):
        CascadeConfig(offer_ttl_seconds=2)
    with pytest.raises(ValueError):
        CascadeConfig(offer_ttl_seconds=1000)
