# Instant Mechanic — AI Diagnostics & Mechanic Dispatch

**Delhi NCR car-care platform:** an AI diagnostic chatbot (chat → diagnosis → booking) plus a Phase 3 mechanic-dispatch cascade — a driver requests help, the nearest skill-matched mechanic gets a time-boxed offer, and exactly one mechanic can win it.

![FastAPI](https://img.shields.io/badge/backend-FastAPI-009485?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/frontend-React-61DAFB?logo=react&logoColor=black)
![pytest](https://img.shields.io/badge/pytest-109%2B%20passed-4C1)
![Bandit](https://img.shields.io/badge/Bandit-0%20High%2FMedium-4C1)
![pip-audit](https://img.shields.io/badge/pip--audit-clean-4C1)
![Trivy](https://img.shields.io/badge/Trivy-0%20fixable%20CRITICAL%2FHIGH-4C1)

> **Status:** migrated to **Azure AI Foundry (`gpt-4.1-mini` via `httpx`)** with custom Foundry guardrails (`instant-mechanic-guardrail` + `automotive-safety-blocklist`), direct/indirect prompt-injection defenses, and ONNX-only YOLO model security — **not deployed**. No live URL, uptime or production smoke result is claimed. An earlier Kotlin/Kafka/H3 dispatch attempt was removed; Phase 3 (below) is the only dispatch implementation.

| | |
|:--|:--|
| **Delivery** | Chat → Turn-2 verdict & inline escalation card → diagnosis → booking flow, plus Phase 3 offer cascade. |
| **AI Provider** | **Azure AI Foundry (`gpt-4.1-mini`)** via `httpx` (replaces Groq & DeBERTa); Bedrock remains optional. |
| **Coverage** | Delhi NCR. Gurugram / Sector 75 is the simulator demo zone, not the boundary. |
| **Automated gates** | **112 pytest passed** (prior full run, 85% coverage) + **45 passed** (latest targeted security/ML run covering Foundry content filters, indirect injection & ONNX SHA-256) · frontend lint/typecheck/build clean (2 pre-existing lint warnings) |

## Contents

1. [Highlights](#1-highlights)
2. [Architecture at a glance](#2-architecture-at-a-glance)
3. [Repository layout](#3-repository-layout)
4. [Core capabilities](#4-core-capabilities)
5. [Quick start](#5-quick-start)
6. [Configuration reference](#6-configuration-reference)
7. [Security & AI safety](#7-security--ai-safety)
8. [Data and concurrency model](#8-data-and-concurrency-model)
9. [Testing strategy](#9-testing-strategy)
10. [Verification gates](#10-verification-gates)
11. [Known limitations](#11-known-limitations)
12. [Deployment runbook](#12-deployment-runbook)
13. [Documentation index](#13-documentation-index)

---

## 1. Highlights

- **Deterministic-first diagnostics.** Chat triage rules run before any AI; the LLM is only used for vague-but-car-related messages, behind an injection guard and a policy router. Unsafe symptoms (smoke, fire, fuel leak, brake failure) always force critical urgency + do-not-drive guidance.
- **Honest AI.** No fabricated detections, prices, ETAs or outcomes. Vision/NLP models are optional and off by default; with no weights the app is fully deterministic. Uploads are "received, not auto-analyzed" unless a real model ran.
- **Phase 3 dispatch without locks.** Driver creates a job → nearest online mechanics with the right skill are ranked → offer #1 is created with a 45 s deadline → accept/decline/timer advances the cascade. Exactly one mechanic wins via DynamoDB conditional writes; no Redis, no Kafka, no broker. With `DISPATCH_BACKEND=memory` (default) the whole flow runs locally with no AWS account.
- **Stateless security layer.** Injection guard, policy router, output safety, PII masking, EXIF-stripping image sanitizer, security headers, rate limiting and structured audit logs — all deterministic, no JWT/encryption keys to manage.

## 2. Architecture at a glance

```
React (Vite, :5173) ──► FastAPI (:8000)
                          │  chat → triage (rules + Turn-2 verdict) → Azure AI Foundry (guarded)
                          │  upload → size/magic/EXIF checks → optional ONNX YOLO (.onnx + SHA-256)
                          │  diagnosis → rules → Azure AI Foundry gpt-4.1-mini → safe fallback
                          │  booking / history
                          │
                          └─► Phase 3 dispatch (app/dispatch/)
                                POST /api/jobs/ → request → offer cascade
                                local:  in-memory store + timers
                                AWS:    DynamoDB (conditional writes) + SQS delayed timers
                                        provisioned by infra/ (CDK), workers in backend/lambdas/
```

Driver data lives in SQLite (single instance). Phase 3 jobs/offers/mechanics live in the dispatch store — in-process locally, DynamoDB in AWS.

## 3. Repository layout

```
src/                      React 19 + Vite 8 + TypeScript 7 + Tailwind 4 driver UI
  api.ts                  typed driver API client (VITE_API_URL)
  components/             Chatbot.tsx (diagnosis widget), Site.tsx (landing/legal pages)
backend/
  app/
    routes/               health, chat, upload, diagnosis, booking, history, jobs (Phase 3)
    services/             triage, ai_service (Groq), media, session_store,
                          vision, nlp, preprocessing, calibration, onnx
    security/             injection guard, policy router, image sanitizer, output
                          safety, PII masking, audit logger, rate-limit middleware
    dispatch/             Phase 3 cascade: store (memory/DynamoDB), SQS timers,
                          notifier, HMAC offer tokens, views, schemas, runtime
    middleware/           security response headers (HSTS, nosniff, DENY, CSP)
    tests/                112 pytest tests + 1 skip (no live AI calls, no model files)
  lambdas/                Mangum API handler + SQS offer-timer worker
  scripts/                calibration + vision-robustness / security-benchmark evals
infra/                    CDK: DynamoDB tables, SQS timer queue + DLQ (see infra/README.md)
docs/                     API, ARCHITECTURE, DEPLOYMENT, CHECKLIST, BURP_SUITE_CHECKLIST,
                          Postman collection, security_evidence/
docker-compose.yml        backend only (single service; see Quick start)
```

## 4. Core capabilities

### Driver flow

Chat with deterministic follow-ups, Turn-2 Drive/Don't Drive verdict + inline escalation card (`Book Mechanic` / `Call` / `WhatsApp`), tappable quick-reply chips, collapsible vehicle bar, context-aware short-answer handling (e.g. `all`, `both`, `none`), and 2-strike off-topic fallback · image/audio/video upload with magic-byte and size validation · structured diagnosis (rules → Azure AI Foundry `gpt-4.1-mini` → safe fallback) · real booking records and history (with compact `Track existing booking` lookup).

### Phase 3 dispatch flow

```
POST /api/jobs/                  job created (NEW)
POST /api/jobs/{id}/request/     candidates ranked (skill + online + haversine)
                                 → OFFERED, offer #1 PENDING for 45 s
accept (signed token)            offer settled + job claimed atomically → ACCEPTED
decline                          → next candidate immediately
timer (SQS delayed message)      offer EXPIRED → next candidate
candidates exhausted             → NO_MECHANIC_FOUND (honest terminal state)
```

- Mechanic accept links carry an HMAC token bound to `(offer, mechanic, expiry)`; driver-facing responses never include it. Notifications carry no phone number and no exact address.
- Two backends, one protocol: `InMemoryStore` for local/tests, `DynamoDBStore` for AWS. The offer timer is an SQS delayed message — DynamoDB TTL is cleanup only, never the expiry mechanism.
- Mechanic accept page (`/offer/<offer_id>?mechanic_id=&token=`) and driver status polling in the chatbot are built; masked calling, live map/WebSocket, payments and Cognito login are not.

### Bedrock agent (optional provider)

Set `AI_PROVIDER=bedrock-agent` and the chat path talks to a **Bedrock Agent** instead of Groq. The agent's tools are Lambda actions (`backend/lambdas/agent_actions.py`): `request_mechanic` (create job + start cascade) and `get_job_status`. Safety stays outside the agent — triage rules, the injection guard and the unsafe-symptom override still run in FastAPI first; the agent only converses and calls tools. Structured diagnosis always uses the Bedrock Converse API (agents return free text). Provision with `cd infra && cdk deploy`, then `python backend/scripts/create_bedrock_agent.py` (see `infra/README.md`). Default provider remains `groq`; Bedrock needs IAM credentials, model access (Anthropic use-case form for Claude models) and quota.

**No AWS handy?** `AI_PROVIDER=local-agent` runs the same tool-calling loop locally on Groq: a chat message asking for a mechanic makes the model call `request_mechanic` itself (demo coordinates when none are given, disclosed in the result). Same tools, same cascade — use it for hands-on demos until Bedrock is activated.

### Service endpoints

| Method & path | Purpose |
|:--|:--|
| `POST /api/chat/` | chat, follow-ups, non-car rejection (200 + `action: reject`) |
| `POST /api/upload/` | validated media storage; real detections only when a model ran |
| `POST /api/diagnosis/` | structured, persisted preliminary diagnosis |
| `POST /api/booking/` · `GET /api/booking/<id>/` | booking create / detail |
| `GET /api/history/<session_id>/` | conversation + diagnosis history |
| `GET /api/health/` | health check |
| `POST /api/jobs/` · `POST /api/jobs/<id>/request/` · `GET /api/jobs/<id>/` | Phase 3 job + cascade |
| `POST /api/offers/<id>/accept/` · `/decline/` | mechanic response (signed token; body or deep-link query form) |
| `GET /api/mechanic/<id>/offers/` · `POST /api/mechanics/presence/` | mechanic inbox + presence |

Contract details: [`docs/API.md`](docs/API.md).

---

## 5. Quick start

### Backend only (no Docker)

```powershell
cd Instant-Mechanic-AI-Diagnostic-Bot\backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
# http://127.0.0.1:8000/api/health/
```

### Full local stack (Docker)

```powershell
cd Instant-Mechanic-AI-Diagnostic-Bot
copy .env.example .env          # required: Compose reads .env; never commit real secrets
docker compose up --build
# FastAPI http://localhost:8000/api/health/
```

Compose runs **only the backend** (SQLite on a named volume, Phase 3 in-memory). The React frontend is not a Compose service — run it on the host:

```bash
npm install
echo VITE_API_URL=http://localhost:8000 > .env.local
npm run dev                     # http://localhost:5173
```

---

## 6. Configuration reference

Source of truth: `backend/app/config.py` + `.env.example`.

| Variable | Default | Notes |
|:--|:--|:--|
| `DEBUG` | `True` (`.env.example`: `False`) | `DJANGO_DEBUG` accepted as legacy alias |
| `DATABASE_URL` | `sqlite+aiosqlite:///./db.sqlite3` | Compose overrides to `/data/db.sqlite3` |
| `MEDIA_ROOT` | `./media` | Compose uses `/data/media` |
| `CORS_ORIGINS` | localhost:5173, 127.0.0.1:5173 | `CORS_ALLOW_ALL` is debug-only |
| `AI_PROVIDER` | `foundry` | `foundry` (default, Azure AI Foundry `gpt-4.1-mini`) \| `local-agent` (Foundry tool-calling) \| `bedrock` \| `bedrock-agent` |
| `FOUNDRY_API_KEY` | empty | server-side only; never committed or logged (redacted in audit logs) |
| `FOUNDRY_ENDPOINT` | empty | auto-detects both `*.services.ai.azure.com/openai/v1` and `*.openai.azure.com/openai/deployments/<name>` |
| `FOUNDRY_MODEL` / `FOUNDRY_API_VERSION` / `FOUNDRY_TIMEOUT_S` | `gpt-4.1-mini` / `2025-01-01-preview` / `20` | Azure AI Foundry model, API version (classic endpoints), and timeout |
| `VISION_MODEL_SHA256` | empty | optional SHA-256 hex digest pinning the `.onnx` weights before loading |
| `BEDROCK_MODEL_ID` | `apac.amazon.nova-lite-v1:0` | Bedrock model / inference profile for Converse + agent |
| `BEDROCK_AGENT_ID` / `BEDROCK_AGENT_ALIAS_ID` | empty / `TSTALIASID` | from `backend/scripts/create_bedrock_agent.py` |
| `MAX_IMAGE_MB` / `MAX_AUDIO_MB` / `MAX_VIDEO_MB` | `10` / `15` / `50` | upload size limits |
| `MAX_VISION_IMAGE_MB` | `5` | vision-path image cap (stricter than `MAX_IMAGE_MB`) |
| `API_RATE_LIMIT_PER_MIN` | `10` | slowapi limit on chat/diagnosis/upload/jobs → `429` + `Retry-After` |
| `CHAT_RATELIMIT_PER_MIN` | `30` | legacy in-memory chat limiter (per process) |
| `MAX_GUARD_HISTORY_MESSAGES` / `MAX_GUARD_CONTEXT_CHARS` / `MAX_GUARD_CONTEXT_TOKENS` / `MAX_LLM_TOKENS` | `6` / `1200` / `600` / `400` | bounded prompt budgets for guarded LLM calls |
| `SECURITY_AUDIT_LOG` | empty | optional JSON-lines file for security events; empty = stdout only |
| `ENABLE_ML_INFERENCE` | `False` | vision/NLP off; every failure falls back safely |
| `VISION_MODEL_PATH` / `VISION_CONF` / `VISION_IMGSZ` | empty / `0.25` / `960` | YOLO model path and inference settings (`iou=0.5` fixed) |
| `NLP_MODEL_PATH` | empty | local transformer classifier; `calibration.json` may sit beside it |
| `DISPATCH_BACKEND` | `memory` | Phase 3 store: `memory` (no AWS) or `dynamodb` |
| `AWS_REGION` | `ap-south-1` | region for DynamoDB/SQS/SNS clients |
| `JOBS_TABLE` / `OFFERS_TABLE` / `MECHANICS_TABLE` | `instant-mechanic-*` | table names from `infra/` |
| `OFFER_TIMER_QUEUE_URL` | empty | SQS timer queue; empty = in-memory scheduler |
| `DISPATCH_SNS_TOPIC_ARN` | empty | empty = log-only notifier |
| `DISPATCH_SIGNING_SECRET` | empty | **required when `DEBUG=False`**; signs mechanic offer links |
| `DISPATCH_OFFER_TTL_SECONDS` / `DISPATCH_MAX_CANDIDATES` | `45` / `5` | offer window (5–900, SQS bound) and cascade depth |
| `VITE_API_URL` | `http://127.0.0.1:8000` | frontend only; no secrets in `VITE_*` |

---

## 7. Security & AI safety

Full rationale, threat model and VAPT log: **[SECURITY_ASSESSMENT.md](SECURITY_ASSESSMENT.md)**; measured figures: **[MODEL_CARD.md](MODEL_CARD.md)**.

| Control | Where | Behaviour |
|:--|:--|:--|
| Azure AI Foundry Custom Guardrail | `instant-mechanic-guardrail` (Azure portal) + `services/ai_service.py` | **Prompt Shields** (Direct Jailbreak + Indirect Attacks = Annotate & Block), **Content Categories** (Input/Output = Medium), **Groundedness Detection** (Output = Annotate & Block when RAG/KB is used), plus custom **`automotive-safety-blocklist`** (`odometer rollback`, `bypass airbag`, `disable abs`, `cut brake line`, `hotwire`, `dpf/cat/def delete`, etc.). HTTP `400` `content_filter` / `ResponsibleAIPolicyViolation` and `finish_reason == "content_filter"` fail safely without leaking provider internals. |
| System Prompt Guardrails | `services/ai_service.py` (`SYSTEM_MECHANIC`) | Enforces (1) **Domain Lock**, (2) **Instruction Hierarchy** (user text/OCR/docs treated as untrusted data), (3) **Safety-Critical Escalation** (stop & call `+91 6392077642`, never bypass safety/emissions/immobilizers), and (4) **Privacy** (no echoing/requesting VINs, plates, phones, addresses). |
| Direct + Indirect Injection Guard | `security/injection_guard.py` | Two-layer deterministic filter on direct chat input plus `sanitize_indirect_text()` dropping suspicious lines from multi-turn history and `[Uploaded ...]` notes before diagnosis egress; audited (`PROMPT_INJECTION_BLOCKED`). |
| YOLO / ONNX Model Security | `services/vision_service.py`, `config.py` | Strict `.onnx`-only path enforcement (blocks pickle/`.pt` deserialization at runtime), optional `VISION_MODEL_SHA256` integrity check before `InferenceSession`, and per-class confidence gates (`0.40` default, `0.50` weak classes). |
| Policy router | `security/policy_router.py` | Chooses deterministic template vs bounded LLM vs human follow-up; safety paths never reach the LLM |
| Output safety | `security/output_safety.py` | Strips unsafe driving advice and fabricated claims (invented prices, guaranteed ETAs/outcomes); critical hazards force stop-and-tow guidance |
| Knowledge base | `services/knowledge.py` | Curated inspection notes per service area, keyword-matched and injected into diagnosis prompts (RAG-lite; Bedrock KB later) |
| Request ID + readiness | `middleware/security_headers.py`, `routes/health.py` | Every response carries `X-Request-ID` (echoed or minted); `/api/health/ready/` checks the DB for load balancers |
| PII masking | `security/pii_masker.py` | Phone/email/VIN/plate masked in memory before provider calls and logs |
| Image sanitizer | `security/image_sanitizer.py` | 5 MB cap, magic-byte JPEG/PNG/WebP validation, EXIF/GPS strip, decompression-bomb guard |
| Security headers | `middleware/security_headers.py` | HSTS, `nosniff`, `DENY`, CSP `default-src 'self'`, `no-referrer`, same-origin COOP/CORP on every response |
| Rate limiting | `security/middleware.py` | slowapi limits → `429` + `Retry-After`, audit-logged |
| Audit logger | `security/audit_logger.py` | PII-redacted JSON-lines security events (`FOUNDRY_API_KEY` redacted) |
| Offer tokens | `dispatch/security.py` | HMAC over (offer, mechanic, expiry); fails closed with `DEBUG=False` and no secret |

Measured security benchmark (local, deterministic — see `MODEL_CARD.md`): **12.09% estimated token reduction**, **100% injection block rate** on the benchmark payloads, **0.00 pp** English/Hinglish false-positive gap. Vision robustness is honestly `skipped` — no weights are present in this repo.

Supporting artifacts: [Postman collection](docs/instant_mechanic.postman_collection.json) (v2.1, 5 folders / 14 requests; [run report](docs/security_evidence/postman_run_report.json) — 47 assertions, 0 failures), [Burp checklist](docs/BURP_SUITE_CHECKLIST.md), [OWASP ZAP v2.17.1 OpenAPI report](docs/security_evidence/zap_report.html) ([JSON](docs/security_evidence/zap_report.json) — 16 URLs scanned, **0 High / 0 Medium / 0 Low / 2 Informational**, incl. `CWE-598` mitigated with `X-Session-ID` header support + `Referrer-Policy: no-referrer`), [CI security job log](docs/security_evidence/ci_security_job.log) (Bandit/pip-audit clean; Trivy 0 fixable CRITICAL/HIGH).

**No fabrication:** uploads are "received, not auto-analyzed" unless a real model returned detections; no invented prices, ETAs, mechanic names, or outcomes. Marketing figures on the site (30,000+ cars, 4.9★, 20-minute SLA) are unverified claims, not measurements.

---

## 8. Data and concurrency model

| Concern | Mechanism |
|:--|:--|
| Session identity | Anonymous UUID capability; no auth in this prototype |
| Driver data | SQLite (SQLAlchemy async); single instance — Compose mounts `/data` |
| Phase 3 job claim | DynamoDB `ConditionExpression`: `attribute_not_exists(accepted_by) AND status IN (SEARCHING, OFFERED)` — exactly one winner, no lock |
| Phase 3 offer settle | Offer must be `PENDING` and unexpired; losers are set `VOIDED`, never left pending |
| Phase 3 expiry | SQS delayed message (0–900 s) treated as a hint; worker re-reads state. DynamoDB TTL is cleanup only |
| Phase 3 idempotency | `offer_id = f"{job_id}-{attempt}"` — retried creates collide instead of duplicating |
| TLS | Terminated at CloudFront/Nginx; the app does not redirect HTTP itself |

---

## 9. Testing strategy

- **112 pytest tests + 1 skip** — API, AI services, ML fallbacks, security suites, bias slice, and Phase 3 (cascade invariants, HTTP contract, moto-backed DynamoDB/SQS contract, SQS worker batch isolation). Every provider interaction is mocked; no API key, model file, broker, or AWS account is needed. Suites were consolidated on 2026-12-08: same-type duplicates merged, assertions preserved.
- **Frontend gates** — `lint`, `typecheck`, `build`.
- **Manual audits** — [`docs/CHECKLIST.md`](docs/CHECKLIST.md) (website + Phase 3 API checks) is a manual checklist, not automated tests.
- **CI** — `.github/workflows/ci.yml`: backend pytest + Docker build, security job (Bandit, pip-audit, Trivy), Compose validation, frontend gates.

---

## 10. Verification gates

Run locally before any deployment:

| Gate | Command | Expected |
|:--|:--|:--|
| Backend tests | `python -m pytest -q` | 112 passed, 1 skipped, 86% coverage |
| Phase 3 (AWS contract) | `python -m pytest -q backend/app/tests/test_dispatch_dynamodb.py` | 3 passed (needs `moto` from `backend/requirements-dev.txt`) |
| Frontend | `npm run lint && npm run typecheck && npm run build` | clean (2 known `react(set-state-in-effect)` warnings, 0 errors) |
| SAST / deps | `bandit -r backend/app -ll -x backend/app/tests` · `pip-audit -r backend/requirements.txt --no-deps --disable-pip` | clean |
| Container scan | Trivy on the built backend image (`CRITICAL,HIGH`, fixable only) | 0 fixable findings |
| Compose | `docker compose config --quiet` (after `copy .env.example .env`) | exit 0 |
| API smoke | `curl http://localhost:8000/api/health/` | `{"status":"ok",...}` |
| Flow smoke | chat → diagnosis → booking; create job → request → accept | 200/201 responses, one winning accept |

These gates were re-run locally on 2026-12-08 (backend 112 passed/1 skipped, frontend lint/typecheck/build clean, Compose config valid). **They are not a live deployment result** — see below.

Reproduce the benchmark numbers:

```powershell
cd Instant-Mechanic-AI-Diagnostic-Bot
python backend/scripts/eval_security_benchmark.py --pytest-count 100
python backend/scripts/eval_vision_robustness.py   # honestly "skipped" without weights
```

---

## 11. Known limitations

- No authentication; a session ID is the only capability. Booking lookup by raw ID without `session_id` is public in this prototype.
- In-memory rate limiting is per process and resets on restart; behind a proxy it depends on trusted headers.
- SQLite + local media = single instance.
- No Alembic: `create_all` creates missing tables only.
- `DISPATCH_BACKEND=memory` is per process — production must use `dynamodb` (two Uvicorn workers do not share jobs).
- Mechanic search is a filtered scan + haversine sort; no geo index yet. Fine for a pilot fleet.
- Masked calling, WebSocket live updates, payments and Cognito login are **not built**. The driver status view polls every 3s (no WebSocket).
- ML weights, calibration data and a trained ETA model are not included. No accuracy numbers are claimed.
- No frontend unit/e2e tests; the checklist is a manual audit.
- **No live deployment, URL, uptime figure or production smoke result exists.**

---

## 12. Deployment runbook

Use this **runbook** to bring the platform live. A deployment counts only after the host passes [Verification gates](#10-verification-gates) with real output and timestamps. Guide: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md); AWS state: [`infra/README.md`](infra/README.md).

1. **Frontend:** `npm run build` → upload `dist/` to S3 → serve through CloudFront with 403/404 → `/index.html` rewrites; set `CORS_ORIGINS` on the API to the CloudFront domain.
2. **Backend:** App Runner (whole FastAPI container) or EC2 + Docker Compose behind Nginx. Set `DEBUG=False`, a real `DISPATCH_SIGNING_SECRET`, and `CORS_ORIGINS`.
3. **Phase 3 state (AWS):** `cd infra && cdk deploy -c stage=dev`, then set `DISPATCH_BACKEND=dynamodb`, `OFFER_TIMER_QUEUE_URL`, table names and `AWS_REGION` on the API. Wire `backend/lambdas/offer_worker.py` to the timer queue.
4. **Verify:** `/api/health/` 200 over HTTPS, then the full chat → diagnosis → booking → job request → accept flow.

---

## 13. Documentation index

- [`docs/API.md`](docs/API.md) — endpoint/status-code contract (incl. Phase 3 dispatch)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — layers and the Phase 3 cascade design
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — deployment guide (nothing deployed yet)
- [`SECURITY_ASSESSMENT.md`](SECURITY_ASSESSMENT.md) — threat model, OWASP 2026 mappings, VAPT findings
- [`MODEL_CARD.md`](MODEL_CARD.md) — measured security benchmark, calibration and vision-robustness status
- [`infra/README.md`](infra/README.md) — CDK stack: tables, queue, deploy and wiring steps
- [`docs/BURP_SUITE_CHECKLIST.md`](docs/BURP_SUITE_CHECKLIST.md) · [Postman collection](docs/instant_mechanic.postman_collection.json) · [`docs/security_evidence/`](docs/security_evidence/README.md) — VAPT tooling, fixtures and captured evidence
- [`docs/CHECKLIST.md`](docs/CHECKLIST.md) — manual website + Phase 3 API audit checklist
- [`AGENTS.md`](AGENTS.md) — binding repo rules and measured state for contributors/agents
