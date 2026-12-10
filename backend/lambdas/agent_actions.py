"""Bedrock Agent action-group Lambda: the tools the agent may call.

Functions (see scripts/create_bedrock_agent.py for the schema):
- ``request_mechanic(session_id?, skill, lat, lng)`` — create a Phase 3 job
  and start the offer cascade; returns the job + current offer (no token).
- ``get_job_status(job_id)`` — poll a job the driver already started.

Bedrock Agents invoke this Lambda with an event like::

    {"actionGroup": "...", "function": "request_mechanic",
     "parameters": [{"name": "skill", "type": "string", "value": "flat_tyre"}, ...],
     "messageVersion": "1.0"}

Errors are returned in the response body (never raised) so the agent can
relay an honest message to the driver instead of failing the turn.

In AWS this Lambda must run with DISPATCH_BACKEND=dynamodb — the in-memory
store does not survive across Lambda invocations.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.dispatch.cascade import DispatchError
from app.dispatch.runtime import get_service
from app.dispatch.views import job_out, offer_out

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _params(event: dict[str, Any]) -> dict[str, Any]:
    """Bedrock sends parameters as a typed list; accept a plain dict too."""
    raw = event.get("parameters")
    if isinstance(raw, dict):
        return raw
    out: dict[str, Any] = {}
    for item in raw or []:
        name, value = item.get("name"), item.get("value")
        if name is None:
            continue
        if item.get("type") == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                pass
        out[name] = value
    return out


def _body(payload: dict[str, Any]) -> dict[str, Any]:
    return {"TEXT": {"body": json.dumps(payload)}}


def _response(event: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "messageVersion": "1.0",
        "response": {
            "actionGroup": event.get("actionGroup", ""),
            "function": event.get("function", ""),
            "functionResponse": {"responseBody": _body(payload)},
        },
    }


def _request_mechanic(params: dict[str, Any]) -> dict[str, Any]:
    service = get_service()
    job = service.create_job(
        session_id=params.get("session_id") or None,
        skill=str(params.get("skill") or "general_repair"),
        lat=float(params["lat"]),
        lng=float(params["lng"]),
    )
    job, offer = service.request(job["job_id"])
    out = job_out(job)
    # The agent/driver never receives the mechanic's accept token.
    out["offer"] = offer_out(offer, with_token=False) if offer else None
    return out


def _get_job_status(params: dict[str, Any]) -> dict[str, Any]:
    service = get_service()
    job = service.get_job(str(params["job_id"]))
    out = job_out(job)
    offer = service.store.get_offer(job["current_offer_id"]) if job.get("current_offer_id") else None
    out["offer"] = offer_out(offer, with_token=False) if offer else None
    return out


HANDLERS = {
    "request_mechanic": _request_mechanic,
    "get_job_status": _get_job_status,
}


def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    fn_name = event.get("function", "")
    fn = HANDLERS.get(fn_name)
    if fn is None:
        return _response(event, {"error": f"Unknown function: {fn_name}"})
    try:
        return _response(event, fn(_params(event)))
    except DispatchError as exc:
        return _response(event, {"error": exc.message, "reason": exc.reason or None})
    except Exception:  # noqa: BLE001 - agent must get a relayable error, not a crash
        logger.exception("agent action failed function=%s", fn_name)
        return _response(event, {"error": "The mechanic request could not be completed. Please try again or call +91 6392077642."})
