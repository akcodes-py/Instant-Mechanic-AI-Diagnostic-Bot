"""Isolated AI provider integration. All AI calls go through this module only.

Providers (``AI_PROVIDER``):
- ``groq`` (default): Groq chat completions.
- ``bedrock``: Amazon Bedrock Converse API (IAM auth, no API key).
- ``bedrock-agent``: Bedrock Agent for free-form chat (tools = Lambda action
  group, see ``backend/lambdas/agent_actions.py``); structured diagnosis
  still uses Converse because agents return free text.

Provides:
- is_configured()
- groq_chat(messages, ...) -> str  (name kept for existing callers/tests)
- groq_structured_diagnosis(context) -> dict | raises AIServiceError

Never raises raw SDK errors to views; always AIServiceError with safe message.
Never logs or returns API keys.
"""
import json
import logging
import re
from app.config import settings
from app.security.output_safety import scrub_fabricated_claims
from app.security.pii_masker import mask_messages, mask_pii, sanitize_llm_output
from app.services.knowledge import knowledge_context

logger = logging.getLogger(__name__)

SYSTEM_MECHANIC = (
    "You are IM Buddy, a senior automobile technician for Instant Mechanic "
    "(Delhi NCR roadside assistance). Be concise, practical, and safety-first. "
    "Only answer car/mechanical topics. Never invent prices, ETAs, mechanic "
    "names, or guaranteed outcomes. Always recommend in-person inspection for "
    "uncertain or safety-critical issues. If symptoms suggest an unsafe vehicle "
    "(smoke, fire, fuel leak, brake failure, overheating, steering loss), tell "
    "the user to stop safely and call +91 6392077642."
)


class AIServiceError(Exception):
    def __init__(self, message: str, kind: str = "provider_error"):
        super().__init__(message)
        self.kind = kind  # missing_key|timeout|rate_limit|invalid_response|provider_error


def provider() -> str:
    return (getattr(settings, "AI_PROVIDER", "groq") or "groq").lower()


def is_configured() -> bool:
    p = provider()
    if p == "bedrock":
        return True  # IAM credentials; boto3 import is checked at call time
    if p == "bedrock-agent":
        return bool(getattr(settings, "BEDROCK_AGENT_ID", ""))
    if p == "local-agent":
        return bool(getattr(settings, "GROQ_API_KEY", ""))
    return bool(getattr(settings, "GROQ_API_KEY", ""))


def _map_error(e: Exception, what: str) -> AIServiceError:
    msg = str(e).lower()
    if "throttl" in msg or "rate" in msg or "429" in msg or "rate_limit" in msg:
        return AIServiceError("AI service is busy. Please try again shortly.", kind="rate_limit")
    if "timeout" in msg or "timed out" in msg:
        return AIServiceError("AI service timed out. Please try again.", kind="timeout")
    logger.warning("%s error: %s", what, type(e).__name__)
    return AIServiceError("AI service is temporarily unavailable.", kind="provider_error")


def _bedrock_client():
    try:
        import boto3
    except ImportError as e:  # pragma: no cover
        raise AIServiceError("AI provider library unavailable.", kind="provider_error") from e
    return boto3.client("bedrock-runtime", region_name=settings.AWS_REGION)


def _finalize_reply(text: str) -> str:
    """Sanitize HTML/scripts and strip fabricated prices/guaranteed ETAs."""
    return scrub_fabricated_claims(sanitize_llm_output(text))[0]


def _converse_text(messages: list, max_tokens: int, temperature: float) -> str:
    """One Bedrock Converse call. ``messages`` are already PII-masked."""
    client = _bedrock_client()
    convo = [
        {"role": "assistant" if m.get("role") == "assistant" else "user",
         "content": [{"text": str(m.get("content") or "")}]}
        for m in messages
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]
    if not convo:
        raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
    resp = client.converse(
        modelId=settings.BEDROCK_MODEL_ID,
        system=[{"text": SYSTEM_MECHANIC}],
        messages=convo,
        inferenceConfig={"maxTokens": int(max_tokens), "temperature": temperature},
    )
    parts = resp.get("outputMessage", {}).get("content", [])
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
    if not text:
        raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
    return _finalize_reply(text)


def _agent_text(prompt: str, session_id: str | None) -> str:
    """One Bedrock Agent invocation; joins the streamed completion chunks."""
    client = _bedrock_client()
    resp = client.invoke_agent(
        agentId=settings.BEDROCK_AGENT_ID,
        agentAliasId=settings.BEDROCK_AGENT_ALIAS_ID,
        sessionId=(session_id or "instant-mechanic")[:100],
        inputText=prompt,
    )
    chunks: list[str] = []
    for event in resp.get("completion", []):
        chunk = event.get("chunk") or {}
        raw = chunk.get("bytes") or b""
        chunks.append(raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw))
    text = "".join(chunks).strip()
    if not text:
        raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
    return _finalize_reply(text)


def _client():
    if not is_configured():
        raise AIServiceError(
            "AI service is not configured on the server.", kind="missing_key"
        )
    try:
        from groq import Groq
    except ImportError as e:  # pragma: no cover
        raise AIServiceError("AI provider library unavailable.", kind="provider_error") from e
    return Groq(api_key=settings.GROQ_API_KEY, timeout=settings.GROQ_TIMEOUT_S)


AGENT_SYSTEM = SYSTEM_MECHANIC + (
    " You can call tools to request a nearby mechanic and check job status. "
    "When the driver asks for a mechanic, call request_mechanic. If they give "
    "an area or landmark but no coordinates, use the demo coordinates "
    "28.4595, 77.0266 (Sector 75, Gurugram) and say it is the demo area. "
    "Never claim a mechanic is coming unless the tool returned an offer."
)

_AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "request_mechanic",
            "description": "Create a roadside-assistance job and offer it to the nearest online mechanic with the needed skill.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string", "description": "battery_jumpstart|flat_tyre|towing|fuel_delivery|key_lockout|general_repair|inspection"},
                    "lat": {"type": "number"},
                    "lng": {"type": "number"},
                },
                "required": ["skill"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_status",
            "description": "Get the current status of a mechanic job by job_id.",
            "parameters": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
    },
]


def _execute_agent_tool(name: str, args: dict, session_id: str | None) -> dict:
    """Run one agent tool against the Phase 3 dispatch service (in-process)."""
    from app.constants import SERVICE_TYPES
    from app.dispatch.runtime import get_service
    from app.dispatch.views import job_out, offer_out

    service = get_service()
    if name == "request_mechanic":
        skill = args.get("skill") if args.get("skill") in SERVICE_TYPES else "general_repair"
        demo = False
        try:
            lat, lng = float(args["lat"]), float(args["lng"])
        except (KeyError, TypeError, ValueError):
            lat, lng, demo = 28.4595, 77.0266, True  # Sector 75 demo area
        job = service.create_job(session_id=session_id, skill=skill, lat=lat, lng=lng)
        job, offer = service.request(job["job_id"])
        out = job_out(job)
        out["offer"] = offer_out(offer, with_token=False) if offer else None
        out["demo_location"] = demo
        return out
    if name == "get_job_status":
        job = service.get_job(str(args.get("job_id") or ""))
        out = job_out(job)
        offer = service.store.get_offer(job["current_offer_id"]) if job.get("current_offer_id") else None
        out["offer"] = offer_out(offer, with_token=False) if offer else None
        return out
    return {"error": f"Unknown tool: {name}"}


def _groq_agent_chat(masked: list, session_id: str | None) -> str:
    """Groq tool-calling loop (max 3 tool rounds) over the dispatch tools."""
    client = _client()
    convo: list[dict] = [{"role": "system", "content": AGENT_SYSTEM}] + list(masked)
    for _ in range(3):
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=convo,
            max_tokens=400,
            temperature=0.4,
            tools=_AGENT_TOOLS,
            tool_choice="auto",
        )
        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []
        if not tool_calls:
            text = (msg.content or "").strip()
            if not text:
                raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
            return _finalize_reply(text)
        convo.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })
        for tc in tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            try:
                result = _execute_agent_tool(tc.function.name, args, session_id)
            except Exception as exc:  # tool errors go back to the model, honestly
                result = {"error": str(getattr(exc, "message", "tool failed"))}
            convo.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result)})
    raise AIServiceError("AI service is temporarily unavailable.", kind="provider_error")


def groq_chat(messages: list, max_tokens: int = 400, session_id: str | None = None) -> str:
    """Free-form assistant reply for nuanced cases. Caller must validate input first.

    User/assistant turns are PII-masked before they leave the process, and the
    reply is stripped of HTML/script content before it is returned.
    Dispatches to Groq, Bedrock Converse, or a Bedrock Agent by AI_PROVIDER.
    """
    masked = mask_messages(messages)
    p = provider()
    if p == "local-agent":
        try:
            return _groq_agent_chat(masked, session_id)
        except AIServiceError:
            raise
        except Exception as e:
            raise _map_error(e, "Local agent chat") from e
    if p in ("bedrock", "bedrock-agent"):
        try:
            if p == "bedrock-agent":
                prompt = "\n".join(
                    str(m.get("content") or "") for m in masked if m.get("role") == "user"
                ).strip()
                if not prompt:
                    raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
                return _agent_text(prompt, session_id)
            return _converse_text(masked, max_tokens, 0.4)
        except AIServiceError:
            raise
        except Exception as e:
            raise _map_error(e, "Bedrock chat") from e
    client = _client()
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[{"role": "system", "content": SYSTEM_MECHANIC}]
            + mask_messages(messages),
            max_tokens=max_tokens,
            temperature=0.4,
        )
        text = (resp.choices[0].message.content or "").strip()
        if not text:
            raise AIServiceError("Empty response from AI provider.", kind="invalid_response")
        return _finalize_reply(text)
    except AIServiceError:
        raise
    except Exception as e:
        msg = str(e).lower()
        if "rate" in msg or "429" in msg or "rate_limit" in msg:
            raise AIServiceError("AI service is busy. Please try again shortly.", kind="rate_limit") from e
        if "timeout" in msg or "timed out" in msg:
            raise AIServiceError("AI service timed out. Please try again.", kind="timeout") from e
        logger.warning("Groq chat error: %s", type(e).__name__)
        raise AIServiceError("AI service is temporarily unavailable.", kind="provider_error") from e


DIAGNOSIS_SCHEMA_HINT = """Return ONLY valid JSON with keys:
{"summary": str, "possible_causes": [str...], "supporting_symptoms": [str...],
"recommended_service": one of [battery_jumpstart, flat_tyre, towing, fuel_delivery, key_lockout, general_repair, inspection],
"next_steps": [str...], "urgency": one of [low, medium, high, critical],
"drive_guidance": str, "safety_warning": str, "inspection_recommended": bool}"""


def groq_structured_diagnosis(symptom_text: str, vehicle: str = "") -> dict:
    # Mask PII, then ground the prompt with workshop knowledge-base notes.
    safe_symptoms = mask_pii(symptom_text)[:4000]
    safe_vehicle = mask_pii(vehicle)
    prompt = (
        f"Vehicle: {safe_vehicle or 'unknown'}\nSymptoms & history:\n{safe_symptoms}\n\n"
        + knowledge_context(safe_symptoms)
        + DIAGNOSIS_SCHEMA_HINT
    )
    if provider() in ("bedrock", "bedrock-agent"):
        # Agents return free text; structured JSON always goes through Converse.
        try:
            raw = _converse_text([{"role": "user", "content": prompt}], 800, 0.3)
            return parse_diagnosis_json(raw)
        except AIServiceError:
            raise
        except Exception as e:
            raise _map_error(e, "Bedrock diagnosis") from e
    client = _client()
    try:
        resp = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_MECHANIC},
                {"role": "user", "content": prompt},
            ],
            max_tokens=800,
            temperature=0.3,
        )
        raw = (resp.choices[0].message.content or "").strip()
        return parse_diagnosis_json(raw)
    except AIServiceError:
        raise
    except Exception as e:
        msg = str(e).lower()
        if "rate" in msg or "429" in msg:
            raise AIServiceError("AI service is busy. Please try again shortly.", kind="rate_limit") from e
        if "timeout" in msg or "timed out" in msg:
            raise AIServiceError("AI service timed out. Please try again.", kind="timeout") from e
        logger.warning("Groq diagnosis error: %s", type(e).__name__)
        raise AIServiceError("AI service is temporarily unavailable.", kind="provider_error") from e


def parse_diagnosis_json(raw: str) -> dict:
    """Extract and validate structured JSON from model output."""
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    candidate = m.group(0) if m else raw
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as e:
        raise AIServiceError("AI returned an unreadable diagnosis.", kind="invalid_response") from e
    allowed_services = {"battery_jumpstart", "flat_tyre", "towing", "fuel_delivery", "key_lockout", "general_repair", "inspection"}
    allowed_urgency = {"low", "medium", "high", "critical"}
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        raise AIServiceError("AI returned an incomplete diagnosis.", kind="invalid_response")
    data.setdefault("possible_causes", [])
    data.setdefault("supporting_symptoms", [])
    data.setdefault("next_steps", [])
    if data.get("recommended_service") not in allowed_services:
        data["recommended_service"] = "general_repair"
    if data.get("urgency") not in allowed_urgency:
        data["urgency"] = "medium"
    data.setdefault("drive_guidance", "")
    data.setdefault("safety_warning", "")
    data.setdefault("inspection_recommended", True)
    # Truncate to sane sizes (avoid DB bloat / prompt injection spill).
    for k in ("possible_causes", "supporting_symptoms", "next_steps"):
        if not isinstance(data[k], list):
            data[k] = []
        data[k] = [str(x)[:300] for x in data[k][:8]]
    data["summary"] = data["summary"][:1000]
    # Improper-output-handling guard: strip script blocks / HTML from every
    # model-authored string before it can be persisted or returned.
    for key in ("summary", "drive_guidance", "safety_warning"):
        data[key] = sanitize_llm_output(str(data.get(key) or ""))
    for key in ("possible_causes", "supporting_symptoms", "next_steps"):
        data[key] = [
            cleaned
            for cleaned in (sanitize_llm_output(item) for item in data[key])
            if cleaned
        ]
    return data
