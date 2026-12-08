"""Phase 3 dispatch endpoints: job creation, offer cascade, mechanic actions.

Security notes:
* Driver-side reads use the 128-bit ``job_id`` as a capability; until Cognito is
  wired in, nothing else identifies the caller.
* Mechanic-side writes require an HMAC token bound to (offer, mechanic, expiry).
  The token is what the SMS deep link carries.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.dispatch.cascade import DispatchError, DispatchService
from app.dispatch.runtime import get_service
from app.dispatch.schemas import JobCreateRequest, MechanicActionRequest, PresenceRequest
from app.dispatch.views import job_out, offer_out
from app.routes.common import error_response
from app.schemas import validation_errors
from app.security.audit_logger import client_ip_from_request, log_security_event
from app.security.middleware import api_rate_limit, limiter

router = APIRouter()


def _dispatch_error(exc: DispatchError) -> JSONResponse:
    payload: dict[str, Any] = {"error": exc.message}
    if exc.reason:
        payload["reason"] = exc.reason
    return JSONResponse(status_code=exc.status_code, content=payload)


def _bad_request(exc: ValidationError) -> JSONResponse:
    return JSONResponse(status_code=400, content=validation_errors(exc))


@router.post("/jobs/")
@limiter.limit(api_rate_limit)
async def create_job(
    request: Request,
    body: dict[str, Any] = Body(...),
    service: DispatchService = Depends(get_service),
):
    try:
        payload = JobCreateRequest.model_validate(body)
    except ValidationError as exc:
        return _bad_request(exc)

    job = service.create_job(
        session_id=payload.session_id,
        skill=payload.skill,
        lat=payload.lat,
        lng=payload.lng,
    )
    return JSONResponse(status_code=201, content=job_out(job))


@router.post("/jobs/{job_id}/request/")
@limiter.limit(api_rate_limit)
async def request_dispatch(
    request: Request,
    job_id: str,
    service: DispatchService = Depends(get_service),
):
    try:
        job, offer = service.request(job_id)
    except DispatchError as exc:
        return _dispatch_error(exc)

    payload = job_out(job)
    # Driver sees the offer's state but never its token.
    payload["offer"] = offer_out(offer, with_token=False) if offer else None
    return payload


@router.get("/jobs/{job_id}/")
async def job_detail(
    job_id: str,
    service: DispatchService = Depends(get_service),
):
    try:
        job = service.get_job(job_id)
    except DispatchError as exc:
        return _dispatch_error(exc)

    payload = job_out(job)
    offer = None
    if job.get("current_offer_id"):
        offer = service.store.get_offer(job["current_offer_id"])
    payload["offer"] = offer_out(offer, with_token=False) if offer else None
    return payload


def _action_credentials(
    body: MechanicActionRequest | None, mechanic_id: str | None, token: str | None
) -> tuple[str | None, str | None]:
    if body is not None:
        return body.mechanic_id, body.token
    return mechanic_id, token


@router.post("/offers/{offer_id}/accept/")
@limiter.limit(api_rate_limit)
async def accept_offer(
    request: Request,
    offer_id: str,
    body: MechanicActionRequest | None = Body(default=None),
    mechanic_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
    service: DispatchService = Depends(get_service),
):
    mid, tok = _action_credentials(body, mechanic_id, token)
    if not mid:
        return error_response(400, "mechanic_id is required.")
    try:
        job = service.accept(offer_id, mid, tok)
    except DispatchError as exc:
        log_security_event(
            "OFFER_ACTION_REJECTED",
            client_ip=client_ip_from_request(request),
            endpoint="/api/offers/accept/",
            status=exc.status_code,
            detail=exc.reason or "rejected",
        )
        return _dispatch_error(exc)
    return {"job": job_out(job)}


@router.post("/offers/{offer_id}/decline/")
@limiter.limit(api_rate_limit)
async def decline_offer(
    request: Request,
    offer_id: str,
    body: MechanicActionRequest | None = Body(default=None),
    mechanic_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
    service: DispatchService = Depends(get_service),
):
    mid, tok = _action_credentials(body, mechanic_id, token)
    if not mid:
        return error_response(400, "mechanic_id is required.")
    try:
        job = service.decline(offer_id, mid, tok)
    except DispatchError as exc:
        return _dispatch_error(exc)
    return {"job": job_out(job)}


@router.get("/mechanic/{mechanic_id}/offers/")
async def mechanic_offers(
    mechanic_id: str,
    service: DispatchService = Depends(get_service),
):
    offers = service.store.list_mechanic_offers(mechanic_id)
    return {
        "mechanic_id": mechanic_id,
        "offers": [
            offer_out(offer) for offer in offers if offer.get("status") == "PENDING"
        ],
    }


@router.post("/mechanics/presence/")
@limiter.limit(api_rate_limit)
async def update_presence(
    request: Request,
    body: dict[str, Any] = Body(...),
    service: DispatchService = Depends(get_service),
):
    try:
        payload = PresenceRequest.model_validate(body)
    except ValidationError as exc:
        return _bad_request(exc)

    mechanic = {
        "mechanic_id": payload.mechanic_id,
        "skill": payload.skill,
        "lat": payload.lat,
        "lng": payload.lng,
        "online": bool(payload.online),
        "rating": payload.rating,
    }
    if payload.phone:
        mechanic["phone"] = payload.phone
    service.store.upsert_mechanic(mechanic)
    # Echo without the phone number: presence is not a contact channel.
    return {"mechanic_id": payload.mechanic_id, "online": mechanic["online"]}
