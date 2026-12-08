"""Constants and small helpers shared by the dispatch layer."""
from __future__ import annotations

import time
import uuid

# A job is created by the driver ("NEW"), the cascade moves it through
# SEARCHING/OFFERED, and it terminates in exactly one of the final states.
JOB_NEW = "NEW"
JOB_SEARCHING = "SEARCHING"
JOB_OFFERED = "OFFERED"
JOB_ACCEPTED = "ACCEPTED"
JOB_NO_MECHANIC = "NO_MECHANIC_FOUND"
JOB_CANCELLED = "CANCELLED"
JOB_COMPLETED = "COMPLETED"

OPEN_JOB_STATUSES = (JOB_NEW, JOB_SEARCHING, JOB_OFFERED)
ACTIVE_JOB_STATUSES = (JOB_SEARCHING, JOB_OFFERED)

OFFER_PENDING = "PENDING"
OFFER_ACCEPTED = "ACCEPTED"
OFFER_DECLINED = "DECLINED"
OFFER_EXPIRED = "EXPIRED"
OFFER_VOIDED = "VOIDED"


def now_ts() -> int:
    """Epoch seconds. One clock for the whole cascade keeps conditions honest."""
    return int(time.time())


def new_job_id() -> str:
    # 128-bit random id: unguessable enough to act as a capability for the
    # driver-side read/write endpoints until Cognito is wired in.
    return uuid.uuid4().hex


def offer_id_for(job_id: str, attempt: int) -> str:
    """Deterministic offer id.

    Determinism is what makes duplicate SQS deliveries harmless: the second
    attempt creates the same item, so ``create_offer_if_absent`` is a no-op.

    The separator is ``-`` because the id travels in a URL path: ``#`` would be
    parsed as a fragment by browsers and by httpx.
    """
    return f"{job_id}-{int(attempt)}"
