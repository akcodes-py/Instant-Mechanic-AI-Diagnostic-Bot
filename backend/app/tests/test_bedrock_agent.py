"""Bedrock provider + agent-action tests. All AWS clients are fakes."""
from __future__ import annotations

import json

import pytest

import lambdas.agent_actions as agent_actions
from app.config import settings
from app.services import ai_service


class FakeBedrock:
    def __init__(self) -> None:
        self.converse_kwargs = None
        self.invoke_kwargs = None

    def converse(self, **kwargs):
        self.converse_kwargs = kwargs
        return {"outputMessage": {"content": [{"text": "<b>Check the belt.</b>"}]}}

    def invoke_agent(self, **kwargs):
        self.invoke_kwargs = kwargs
        return {"completion": [
            {"chunk": {"bytes": b"Is the noise "}},
            {"chunk": {"bytes": b"louder when turning?"}},
        ]}


@pytest.fixture()
def bedrock(monkeypatch):
    fake = FakeBedrock()
    monkeypatch.setattr(settings, "AI_PROVIDER", "bedrock")
    monkeypatch.setattr(ai_service, "_bedrock_client", lambda: fake)
    return fake


def test_bedrock_chat_uses_converse_and_sanitizes(bedrock):
    reply = ai_service.groq_chat([{"role": "user", "content": "call 9876543210, belt noise?"}])
    assert reply == "Check the belt."
    assert bedrock.converse_kwargs["modelId"] == settings.BEDROCK_MODEL_ID
    assert bedrock.converse_kwargs["system"][0]["text"] == ai_service.SYSTEM_MECHANIC
    sent = bedrock.converse_kwargs["messages"][0]["content"][0]["text"]
    assert "9876543210" not in sent  # PII masked before leaving the process


def test_bedrock_structured_diagnosis_parses_json(bedrock, monkeypatch):
    payload = {
        "summary": "Worn belt.", "possible_causes": ["belt"], "supporting_symptoms": ["noise"],
        "recommended_service": "general_repair", "next_steps": ["Inspect belt"],
        "urgency": "medium", "drive_guidance": "Drive gently.", "safety_warning": "",
        "inspection_recommended": True,
    }
    monkeypatch.setattr(
        bedrock, "converse",
        lambda **kw: {"outputMessage": {"content": [{"text": json.dumps(payload)}]}},
    )
    out = ai_service.groq_structured_diagnosis("belt squeals", "Swift 2019")
    assert out["summary"] == "Worn belt."
    assert out["recommended_service"] == "general_repair"


def test_bedrock_agent_chat_joins_stream(monkeypatch):
    fake = FakeBedrock()
    monkeypatch.setattr(settings, "AI_PROVIDER", "bedrock-agent")
    monkeypatch.setattr(settings, "BEDROCK_AGENT_ID", "AGENT123")
    monkeypatch.setattr(ai_service, "_bedrock_client", lambda: fake)

    reply = ai_service.groq_chat(
        [{"role": "user", "content": "noise when turning?"}], session_id="sess-1"
    )
    assert reply == "Is the noise louder when turning?"
    assert fake.invoke_kwargs["agentId"] == "AGENT123"
    assert fake.invoke_kwargs["sessionId"] == "sess-1"


def test_bedrock_throttling_maps_to_rate_limit(bedrock, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("ThrottlingException: Too many tokens per day")

    monkeypatch.setattr(bedrock, "converse", boom)
    with pytest.raises(ai_service.AIServiceError) as exc:
        ai_service.groq_chat([{"role": "user", "content": "hi there"}])
    assert exc.value.kind == "rate_limit"


class FakeDispatch:
    def __init__(self) -> None:
        self.job = {
            "job_id": "job-1", "session_id": "s1", "skill": "flat_tyre",
            "lat": 28.4595, "lng": 77.0266, "status": "OFFERED",
            "candidates": ["m1"], "next_index": 0, "current_offer_id": "job-1-0",
            "created_at": 1, "updated_at": 1,
        }
        self.offer = {
            "offer_id": "job-1-0", "job_id": "job-1", "mechanic_id": "m1",
            "attempt": 0, "status": "PENDING", "created_at": 1, "expires_at": 46,
        }

    def create_job(self, **kwargs):
        return dict(self.job)

    def request(self, job_id):
        return dict(self.job), dict(self.offer)

    def get_job(self, job_id):
        return dict(self.job)

    class _Store:
        def get_offer(self, offer_id):
            return {
                "offer_id": "job-1-0", "job_id": "job-1", "mechanic_id": "m1",
                "status": "PENDING", "expires_at": 46, "created_at": 1,
            }

    store = _Store()


def _event(fn, params):
    return {
        "actionGroup": "dispatch-actions",
        "function": fn,
        "parameters": [
            {"name": k, "type": "number" if isinstance(v, (int, float)) else "string", "value": str(v)}
            for k, v in params.items()
        ],
        "messageVersion": "1.0",
    }


def test_agent_action_request_mechanic_returns_job_without_token(monkeypatch):
    monkeypatch.setattr(agent_actions, "get_service", lambda: FakeDispatch())
    resp = agent_actions.handler(_event("request_mechanic", {
        "skill": "flat_tyre", "lat": 28.4595, "lng": 77.0266, "session_id": "s1",
    }))
    body = json.loads(resp["response"]["functionResponse"]["responseBody"]["TEXT"]["body"])
    assert body["job_id"] == "job-1"
    assert body["status"] == "OFFERED"
    assert "token" not in body["offer"]


def test_agent_action_unknown_function_and_status(monkeypatch):
    monkeypatch.setattr(agent_actions, "get_service", lambda: FakeDispatch())
    unknown = agent_actions.handler(_event("delete_everything", {}))
    body = json.loads(unknown["response"]["functionResponse"]["responseBody"]["TEXT"]["body"])
    assert "Unknown function" in body["error"]

    status = agent_actions.handler(_event("get_job_status", {"job_id": "job-1"}))
    body = json.loads(status["response"]["functionResponse"]["responseBody"]["TEXT"]["body"])
    assert body["status"] == "OFFERED"
