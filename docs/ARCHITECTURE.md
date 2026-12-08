# Architecture

```
Browser (React+Vite+TS+Tailwind, S3 + CloudFront)
  │  fetch (VITE_API_URL only, no secrets)
  ▼
FastAPI + Uvicorn (AWS EC2, async SQLAlchemy + aiosqlite, media at MEDIA_ROOT)
  ├─ app/main.py           — app, CORS, lifespan (create tables + media dir), router mounts
  ├─ app/routes/           — health, chat, upload, diagnosis, booking, history
  ├─ app/schemas.py        — Pydantic request models + JSON serializers
  ├─ app/models.py         — SQLAlchemy models (same 5 tables)
  ├─ app/database.py       — async engine, session factory, init_db
  ├─ app/services/
  │   ├─ triage.py         — deterministic: relevance gate, follow-ups, 8 symptom rules (incl. airbag), safety override
  │   ├─ ai_service.py     — ONLY Groq calls (chat + structured diagnosis), error mapping, JSON validation
  │   ├─ media.py          — extension + magic-byte checks, size limits, safe filenames
  │   ├─ session_store.py  — session lookup, history text, message counts, in-memory rate limiting
  │   ├─ vision_service.py — optional cached Ultralytics YOLO warning-light detection (safe fallback)
  │   ├─ nlp_service.py    — optional transformer symptom classifier (lazy, safe fallback)
  │   ├─ preprocessing.py  — optional CLAHE/sharpen/contrast + blur/darkness checks
  │   ├─ calibration.py    — temperature scaling, split conformal prediction, routing
  │   └─ onnx_service.py   — optional ONNX Runtime INT8 inference + timing helper
   ├─ app/security/
   │   ├─ injection_guard.py   — ShopAssist two-layer filter + multi-turn thread sanitizer
   │   ├─ policy_router.py     — template / HITL / bounded-LLM routing + MAPIE sufficiency gate
   │   ├─ image_sanitizer.py   — magic bytes, 5 MB cap, in-memory EXIF/GPS strip, enum-only vision handoff
   │   ├─ output_safety.py     — critical hazard override, unsafe-advice and hidden-context scrub
   │   └─ middleware.py        — slowapi 429 + Retry-After, security headers, log PII scrub
  └─ app/config.py         — pydantic-settings, env-driven, CORS allowlist, ML paths/flags
```

## Database
- `chat_sessions` (UUID, vehicle_* fields, timestamps)
- `chat_messages` (session FK, role user/assistant/system, content, ai_used, index on session+created_at)
- `media_uploads` (session FK, file path outside executable paths, original_name, mime, size, kind, analyzed flag + honest note; true only when a detection was stored)
- `diagnoses` (session FK, summary, JSON lists, recommended_service, urgency, drive/safety text, inspection_recommended, ai_generated, index on session+created_at)
- `bookings` (session FK nullable SET NULL, diagnosis FK nullable SET NULL, name/phone/service/location..., status pending default, indexes on created_at/phone)
- Anonymous UUID sessions (no auth per assignment scope); session isolation enforced on booking/diagnosis/history reads.

## AI / ML minimization
1. Reject/greet/follow-up deterministically (zero AI) for empty, greeting, irrelevant, and rule-matched inputs.
2. Groq chat used only for vague-but-car-related multi-word inputs with history (single follow-up question).
3. Diagnosis: rule match → no AI; else optional local classifier when `ENABLE_ML_INFERENCE=True` → else Groq structured JSON (validated, normalized) → else safe generic fallback. Booking never needs AI.
4. ML is off by default and every model load/inference failure returns a safe empty result. Uploads are analyzed only by a real configured model; audio/video are never transcribed. Unsafe-symptom handling and relevance decisions stay deterministic.

## Phase 3 dispatch (AWS-native)

Phase 3 implements the matching loop with three DynamoDB tables and one SQS
queue (see `infra/`), and keeps all ordering logic in Python. It replaces an
earlier Kotlin/Kafka/H3 dispatch attempt that was removed on 2026-12-08; only
the state-machine design was carried over:

```
POST /api/jobs/            job NEW
POST /api/jobs/{id}/request/   candidate list (haversine, skill, online)
        |                       NEW -> OFFERED (conditional write)
        v
   offer PENDING (expires_at = now + 45s)
        |  SQS delayed message (DelaySeconds = TTL)
        |  notifier: SNS/SMS/push (no phone, no address)
        v
   accept   -> settle offer PENDING->ACCEPTED (condition: unexpired)
            -> claim job  (condition: no accepted_by AND status IN
                           SEARCHING/OFFERED)
   decline  -> settle PENDING->DECLINED -> advance
   timer    -> settle PENDING->EXPIRED  -> advance
        |
        v
   next candidate / NO_MECHANIC_FOUND
```

- **No locks.** "Exactly one winner" is a DynamoDB `ConditionExpression`, not a
  Redis lease. Losing offers are explicitly `VOIDED`, never left `PENDING`.
- **Timers are hints.** The worker re-reads the offer and acts only if it is
  still `PENDING` and past `expires_at`; duplicate or late SQS deliveries are
  no-ops. DynamoDB TTL on `expires_at` is cleanup only — it is far too slow to
  enforce a 45-second deadline.
- **Idempotent offer ids.** `offer_id = f"{job_id}-{attempt}"`, so a retried
  create collides with `attribute_not_exists` instead of duplicating an offer.
- **Two backends, one protocol.** `InMemoryStore` backs tests and local dev;
  `DynamoDBStore` backs production. Both are exercised: moto tests assert the
  conditional expressions, including the two-offer race.
- **Degraded mode is honest.** No candidate → `NO_MECHANIC_FOUND`. No signing
  secret with `DEBUG=False` → offer tokens cannot be minted or verified, and
  accepts fail closed rather than trusting a guessable link.
- **What is not built yet:** masked calling, live map/WebSocket, payments,
  Cognito identities, and the compute stack for the API/worker.
