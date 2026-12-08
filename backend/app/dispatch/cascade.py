"""The offer cascade: create a job, offer it to mechanics one at a time.

Invariants (all enforced with conditional writes, never with sleeps or locks):

1. A job is accepted by at most one mechanic.
2. An offer can only be accepted while it is ``PENDING`` and unexpired.
3. A repeated timer/decline message can never advance the cascade twice.
4. Every terminal state is reachable without fabricating success.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.dispatch import types as t
from app.dispatch.notify import Notifier
from app.dispatch.scheduler import TimerScheduler
from app.dispatch.security import verify_offer_token
from app.dispatch.store import DispatchStore


class DispatchError(RuntimeError):
    status_code = 400

    def __init__(self, message: str, *, reason: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason


class NotFound(DispatchError):
    status_code = 404


class Forbidden(DispatchError):
    status_code = 403


class Conflict(DispatchError):
    status_code = 409


@dataclass(frozen=True)
class CascadeConfig:
    offer_ttl_seconds: int = 45
    max_candidates: int = 5

    def __post_init__(self) -> None:
        # SQS DelaySeconds caps at 900; anything outside 5..900 is a bug.
        if not 5 <= int(self.offer_ttl_seconds) <= 900:
            raise ValueError("offer_ttl_seconds must be between 5 and 900")
        if not 1 <= int(self.max_candidates) <= 50:
            raise ValueError("max_candidates must be between 1 and 50")


class DispatchService:
    def __init__(
        self,
        store: DispatchStore,
        scheduler: TimerScheduler,
        notifier: Notifier,
        config: CascadeConfig | None = None,
        clock: Callable[[], int] = t.now_ts,
    ) -> None:
        self.store = store
        self.scheduler = scheduler
        self.notifier = notifier
        self.config = config or CascadeConfig()
        self.clock = clock

    # -- jobs ---------------------------------------------------------------
    def create_job(
        self, *, session_id: str | None, skill: str, lat: float, lng: float
    ) -> dict[str, Any]:
        now = self.clock()
        job = {
            "job_id": t.new_job_id(),
            "session_id": session_id or "",
            "skill": skill,
            "lat": float(lat),
            "lng": float(lng),
            "status": t.JOB_NEW,
            "candidates": [],
            "next_index": 0,
            "current_offer_id": "",
            "created_at": now,
            "updated_at": now,
        }
        self.store.create_job(job)
        return job

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFound("Job not found.")
        return job

    def request(self, job_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Start the cascade. Idempotent: a second call returns the live offer."""
        job = self.get_job(job_id)
        if job["status"] in t.ACTIVE_JOB_STATUSES:
            return job, self._current_offer(job)
        if job["status"] != t.JOB_NEW:
            raise Conflict(
                f"Job is {job['status']} and cannot be dispatched.", reason="not_open"
            )

        candidates = self.store.find_mechanics(
            job["skill"], float(job["lat"]), float(job["lng"]), self.config.max_candidates
        )
        now = self.clock()

        if not candidates:
            closed = self.store.transition_job(
                job_id,
                {"status": t.JOB_NEW, "accepted_by": None},
                {"status": t.JOB_NO_MECHANIC, "updated_at": now},
            )
            if closed:
                self.notifier.job_finished(self.get_job(job_id), "no_mechanic")
            return self.get_job(job_id), None

        mechanic_ids = [m["mechanic_id"] for m in candidates]
        offer_id = t.offer_id_for(job_id, 0)

        # Claim NEW -> OFFERED. Only one caller can win, so a double-click
        # cannot start two cascades.
        claimed = self.store.transition_job(
            job_id,
            {"status": t.JOB_NEW, "accepted_by": None},
            {
                "status": t.JOB_OFFERED,
                "candidates": mechanic_ids,
                "next_index": 0,
                "current_offer_id": offer_id,
                "updated_at": now,
            },
        )
        if not claimed:
            job = self.get_job(job_id)
            return job, self._current_offer(job)

        job = self.get_job(job_id)
        offer = self._create_offer(job, mechanic_ids[0], 0)
        return job, offer

    # -- the cascade --------------------------------------------------------
    def tick(self, offer_id: str, job_id: str, attempt: int) -> bool:
        """Handle an offer-expiry timer. Safe with stale or duplicate input."""
        offer = self.store.get_offer(offer_id)
        if not offer or offer["status"] != t.OFFER_PENDING:
            return False
        now = self.clock()
        if now < int(offer["expires_at"]):
            return False  # early delivery: the offer is still live
        if not self.store.settle_offer(offer_id, t.OFFER_PENDING, t.OFFER_EXPIRED, now):
            return False
        self._advance(job_id, attempt)
        return True

    def decline(self, offer_id: str, mechanic_id: str, token: str | None) -> dict[str, Any]:
        offer = self._authorised_offer(offer_id, mechanic_id, token)
        if offer["status"] == t.OFFER_DECLINED:
            return self.get_job(offer["job_id"])  # idempotent retry
        if offer["status"] != t.OFFER_PENDING:
            raise Conflict("This offer is no longer open.", reason="not_pending")

        now = self.clock()
        if not self.store.settle_offer(offer_id, t.OFFER_PENDING, t.OFFER_DECLINED, now):
            raise Conflict("This offer is no longer open.", reason="not_pending")
        self._advance(offer["job_id"], int(offer["attempt"]))
        return self.get_job(offer["job_id"])

    def accept(self, offer_id: str, mechanic_id: str, token: str | None) -> dict[str, Any]:
        offer = self._authorised_offer(offer_id, mechanic_id, token)
        now = self.clock()

        if offer["status"] == t.OFFER_ACCEPTED:
            return self.get_job(offer["job_id"])  # idempotent retry
        if offer["status"] != t.OFFER_PENDING:
            raise Conflict("This offer is no longer open.", reason="not_pending")

        if now >= int(offer["expires_at"]):
            if self.store.settle_offer(offer_id, t.OFFER_PENDING, t.OFFER_EXPIRED, now):
                self._advance(offer["job_id"], int(offer["attempt"]))
            raise Conflict("This offer has expired.", reason="expired")

        # Step 1: take the offer while it is provably live.
        if not self.store.settle_offer(
            offer_id, t.OFFER_PENDING, t.OFFER_ACCEPTED, now, require_unexpired=True
        ):
            raise Conflict("This offer is no longer open.", reason="not_pending")

        # Step 2: win the job. If a rival offer settled a moment earlier this
        # write fails, and we release the offer rather than lie to the mechanic.
        if not self.store.claim_job(offer["job_id"], mechanic_id, offer_id, now):
            self.store.settle_offer(offer_id, t.OFFER_ACCEPTED, t.OFFER_VOIDED, now)
            raise Conflict("Another mechanic accepted this job.", reason="taken")

        job = self.get_job(offer["job_id"])
        self.notifier.job_finished(job, "accepted")
        return job

    # -- internals ----------------------------------------------------------
    def _authorised_offer(
        self, offer_id: str, mechanic_id: str, token: str | None
    ) -> dict[str, Any]:
        offer = self.store.get_offer(offer_id)
        if offer is None:
            raise NotFound("Offer not found.")
        if offer["mechanic_id"] != mechanic_id:
            raise Forbidden("This offer belongs to another mechanic.")
        if not verify_offer_token(token, offer_id, mechanic_id, int(offer["expires_at"])):
            raise Forbidden("Invalid or missing offer token.")
        return offer

    def _current_offer(self, job: dict[str, Any]) -> dict[str, Any] | None:
        offer_id = job.get("current_offer_id")
        if not offer_id:
            return None
        return self.store.get_offer(offer_id)

    def _create_offer(
        self, job: dict[str, Any], mechanic_id: str, attempt: int
    ) -> dict[str, Any]:
        now = self.clock()
        offer = {
            "offer_id": t.offer_id_for(job["job_id"], attempt),
            "job_id": job["job_id"],
            "mechanic_id": mechanic_id,
            "attempt": int(attempt),
            "status": t.OFFER_PENDING,
            "created_at": now,
            "expires_at": now + int(self.config.offer_ttl_seconds),
        }
        created = self.store.create_offer_if_absent(offer)
        if created:
            # Timer first: if scheduling fails, the offer was never announced.
            self.scheduler.schedule(
                offer["offer_id"],
                job["job_id"],
                attempt,
                int(self.config.offer_ttl_seconds),
            )
            self.notifier.offer_created(offer, job)
        return offer

    def _advance(self, job_id: str, attempt: int) -> None:
        job = self.store.get_job(job_id)
        if job is None or job.get("accepted_by"):
            return
        if job["status"] not in t.ACTIVE_JOB_STATUSES:
            return
        # Stale or duplicate timer for an older attempt: ignore.
        if int(job["next_index"]) != int(attempt):
            return

        candidates: list[str] = list(job.get("candidates") or [])
        next_index = int(attempt) + 1
        now = self.clock()

        if next_index >= len(candidates):
            self._finish_without_mechanic(
                job_id,
                expected_index=int(attempt),
                expected_status=t.JOB_OFFERED,
                reason="candidates_exhausted",
            )
            return

        mechanic_id = candidates[next_index]
        offer_id = t.offer_id_for(job_id, next_index)

        claimed = self.store.transition_job(
            job_id,
            {"next_index": int(attempt), "status": t.JOB_OFFERED, "accepted_by": None},
            {
                "next_index": next_index,
                "current_offer_id": offer_id,
                "updated_at": now,
            },
        )
        if not claimed:
            return
        self._create_offer(job, mechanic_id, next_index)

    def _finish_without_mechanic(
        self, job_id: str, *, expected_index: int, expected_status: str, reason: str
    ) -> None:
        now = self.clock()
        closed = self.store.transition_job(
            job_id,
            {
                "next_index": int(expected_index),
                "accepted_by": None,
                "status": expected_status,
            },
            {"status": t.JOB_NO_MECHANIC, "updated_at": now},
        )
        if closed:
            self.notifier.job_finished(self.get_job(job_id), reason)
