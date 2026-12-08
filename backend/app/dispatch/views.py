"""JSON shapes for the dispatch API. Keep serialization out of the cascade."""
from __future__ import annotations

from typing import Any

from app.dispatch.security import make_offer_token


def job_out(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"],
        "session_id": job.get("session_id") or None,
        "skill": job["skill"],
        "location": {"lat": float(job["lat"]), "lng": float(job["lng"])},
        "status": job["status"],
        "candidates": len(job.get("candidates") or []),
        "current_offer_id": job.get("current_offer_id") or None,
        "accepted_by": job.get("accepted_by") or None,
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
    }


def offer_out(offer: dict[str, Any], *, with_token: bool = True) -> dict[str, Any]:
    payload = {
        "offer_id": offer["offer_id"],
        "job_id": offer["job_id"],
        "mechanic_id": offer["mechanic_id"],
        "status": offer["status"],
        "expires_at": offer["expires_at"],
        "created_at": offer["created_at"],
    }
    if with_token:
        # Only returned to the mechanic the offer belongs to (or in the SMS
        # deep link). Driver-facing views must pass with_token=False.
        payload["token"] = make_offer_token(
            offer["offer_id"], offer["mechanic_id"], int(offer["expires_at"])
        )
        payload["accept_url"] = (
            f"/api/offers/{offer['offer_id']}/accept"
            f"?mechanic_id={offer['mechanic_id']}&token={payload['token']}"
        )
    return payload
