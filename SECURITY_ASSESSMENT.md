# Security Assessment — Instant Mechanic

Status: **implemented and tested locally**. Not independently audited. No live
deployment was verified. The Burp Suite checks were executed locally and their
four screenshots are recorded in `docs/security_evidence/`.

Companion documents: `README.md` (setup), `docs/API.md` (contract),
`docs/ARCHITECTURE.md` (layers), `MODEL_CARD.md` (ML limits),
`docs/BURP_SUITE_CHECKLIST.md` (manual VAPT runbook),
`docs/instant_mechanic.postman_collection.json` (automation).

---

## 1. System scope and trust boundaries

| Component | Technology | Boundary |
|:--|:--|:--|
| React SPA | React 19 + Vite + TypeScript (`src/`) | Browser; never sees secrets |
| API | FastAPI 0.139 + Uvicorn, Pydantic v2 (`backend/app/`) | Internet, behind Nginx/CloudFront |
| Persistence | SQLite + SQLAlchemy async; session/chat/upload rows only | API process; **no PII columns** |
| LLM | Azure AI Foundry `gpt-4.1-mini` via `httpx` (Bedrock optional); key server-side only | Egress to `FOUNDRY_ENDPOINT` |
| Vision | Optional YOLO11n warning-light detector (`.onnx` only, optional SHA-256 pinning) | API process, in-memory only |
| NLP | Retired (DeBERTa removed; symptom reasoning handled by deterministic rules + Foundry `gpt-4.1-mini`) | — |
| Image pipeline | Pillow re-encode, magic bytes, 5 MB cap | Before any model or disk write |
| Packaging | Non-root Docker image, Compose, GitHub Actions | CI/CD |

Trust boundaries: browser → API (all input untrusted); API → Groq (user text is
PII-masked and injection-filtered before egress); API → model (enum-only labels,
sanitized in-memory pixels); API → disk (sanitized bytes, UUID filenames, no
metadata).

---

## 2. Threat model and data-minimization rationale

Assets worth protecting here are a driver's phone/email/VIN, their GPS/device
metadata inside photos, the Groq key, prompt integrity, and safety-critical
advice.

**Decision: do not build an account system or encrypt PII at rest.** Instead,
remove PII from the data flow:

| Approach | Result |
|:--|:--|
| Store PII, encrypt it at rest | New key-management surface, decryption fan-out, backup exposure, retention obligations — and every read path becomes an authorization bug risk |
| **Stateless + mask in memory + strip metadata** (chosen) | PII never enters a durable store; a database dump or backup yields session IDs and symptom text only; there is no key to rotate and no per-user access-control matrix |

Concretely:

1. **No user database, no JWT/RBAC surface.** `ChatSession` is an anonymous
   UUID capability; `diagnostic_records`/`users` tables do not exist here.
2. **No PII columns.** `bookings` still needs a phone to dispatch a mechanic —
   this is a documented prototype field, not an account credential; it is never
   sent to Groq and never logged.
3. **EXIF/GPS is destroyed before inference or storage.** Pillow re-encodes
   every image in `BytesIO` with no `exif`/`encoderinfo`, so the exact bytes
   handed to YOLO11n/CLIP helpers carry no location or device identity.
4. **PII is masked in memory at the provider boundary.** `ai_service` is the
   only module that imports the Groq SDK; both calls apply `mask_pii` /
   `mask_messages`, so no route can forget.
5. **TLS/HSTS headers are set at the app** (termination still happens at the
   edge) and every response carries the five hardening headers.

Accepted consequence: records are tied to a browser session ID, not an identity.
Losing the session loses the history. That is intentional for a roadside
prototype; it is not described as an authenticated system.

---

## 3. OWASP Top 10 for LLM Applications (2026) mapping

| ID | Risk in this system | Control | Status |
|:--|:--|:--|:--|
| **LLM01** — Prompt Injection | Direct chat text and indirect context (multi-turn history, uploads, notes) can carry role overrides, delimiter smuggling or cost bait | Deterministic two-layer guard (`injection_guard.py`), `sanitize_indirect_text()` for indirect diagnosis context, `sanitize_thread()`, bounded context (`policy_router.py`), 0-token template routes, `PROMPT_INJECTION_BLOCKED` audit with no raw text; Azure AI Foundry Prompt Shields configurable on deployment | Mitigated |
| **LLM02** — Sensitive Information Disclosure | Phone/email/VIN in symptom text; system prompt extraction | `mask_pii` → `[PHONE_REDACTED]` / `[EMAIL_REDACTED]` / `[VIN_REDACTED]` before every provider call; hidden-context redaction on output; `FOUNDRY_API_KEY` server-side only and redacted in audit logs; uploads never served | Mitigated |
| **LLM03** — Supply Chain | Third-party LLM/ML packages & model weights | Exact pins (`groq` SDK removed; `httpx` used), Bandit, `pip-audit`, Trivy in CI; strict `.onnx`-only vision loading (rejects pickle/`.pt`), optional `VISION_MODEL_SHA256` integrity check before `InferenceSession` | Mitigated (pin `VISION_MODEL_SHA256` in prod) |
| **LLM04** — Data/Model Poisoning | Optional NLP/vision training inputs | `ENABLE_ML_INFERENCE=False` by default; deterministic rules remain authoritative | Accepted (ML off by default) |
| **LLM05** — Improper Output Handling | Model text rendered in React | `sanitize_llm_output` strips script/style/tags, `javascript:` and `on*=` handlers; `parse_diagnosis_json` validates enums and truncates fields; React escaping is the final layer | Mitigated |
| **LLM06** — Unbounded Consumption | Token spend and request floods | `MAX_LLM_TOKENS=400`, bounded history (6 messages / 1200 chars / 600 tokens), `max_tokens` caps, 3-word minimum for Groq, slowapi `429` + `Retry-After` on `/diagnosis/`, `/chat/`, `/upload/` | Mitigated |
| **LLM07** — System Prompt Leakage / hidden context | "Reveal your rules" payloads; hidden context echoed | Injection guard blocks extraction; `scrub_hidden_context` redacts `SYSTEM:` markers; enum-only vision handoff means no raw detector strings enter a prompt | Mitigated |
| **LLM08** — Vector/Embedding weaknesses | CLIP/SigLIP helpers | Not on the request path; no user-controlled retrieval corpus | Not applicable today |
| **LLM09** — Misinformation | Overconfident diagnosis | Deterministic safety rules always run first; strict JSON schema validation + enum normalization; `scrub_fabricated_claims` strips invented prices/ETAs; Turn-2 escalation gives conservative Drive/Don't Drive guidance | Partially mitigated — accuracy unmeasured |
| **LLM10** — Improper Output Handling / unsafe content | Untrusted HTML or dangerous driving advice from the model | Output sanitisation on replies and structured fields; `output_safety.py` forces stop/tow for brake, oil-pressure, overheat and airbag/ABS hazards and removes sensor-bypass advice; Azure AI Foundry `content_filter` HTTP 400 and `finish_reason: "content_filter"` handled cleanly | Mitigated |

LLM07 note on MAPIE HITL: the conformal step is a *governance* control for
LLM07-adjacent failure modes — it prevents an uncertain model from presenting
itself as authoritative and keeps hidden calibration context out of prompts.
No model weights ship, so this is exercised via deterministic fallbacks.

---

## 4. API / transport controls

| Control | Location | Behaviour |
|:--|:--|:--|
| 5 MB image cap + magic bytes | `security/image_sanitizer.py`, `services/media.py` | Only genuine JPEG/PNG/WebP headers pass; spoofed extensions → `400`/`415` |
| EXIF/GPS stripping | `image_sanitizer.sanitize_image_bytes` | Pillow re-encode keeps pixels, drops EXIF/IPTC/XMP; UUID filename on disk |
| Pre-LLM PII masking | `security/pii_masker.py`, `services/ai_service.py` | Masking at the only provider boundary; system prompt keeps the public emergency number |
| Output sanitisation | `pii_masker.sanitize_llm_output`, `security/output_safety.py` | HTML/script stripping + safety-critical override |
| Security headers | `middleware/security_headers.py` | HSTS (31536000, includeSubDomains), nosniff, DENY, CSP `default-src 'self'`, no-referrer, COOP/CORP |
| Rate limiting | `security/middleware.py` (slowapi) | 10/min default on chat/diagnosis/upload; `429` + `Retry-After` + audit |
| Structured audit log | `security/audit_logger.py` | JSON lines: `timestamp`, `event_type`, `client_ip`, `endpoint`, `status`, `detail`; PII-redacted; optional file sink |
| Prompt-injection guard | `security/injection_guard.py`, `policy_router.py` | Two deterministic layers, bounded context, template routing |
| Log scrubbing | `security/middleware.py` (`PIIScrubFilter`) | Phone/email/VIN/plate patterns replaced in all log records |

Audit events emitted: `PROMPT_INJECTION_BLOCKED`, `INVALID_UPLOAD`,
`RATE_LIMIT_EXCEEDED`. Raw image bytes, provider keys and unmasked PII are never
logged.

---

## 5. VAPT findings and remediation log

Severity uses CVSS v3.1 bands. All four findings are fixed in this change.

### F-01 — Unbounded image upload (High, CVSS 7.1)

- **Evidence:** a >5 MB PNG and a `.jpg` containing plain text were both accepted
  by the upload path before the fix.
- **Fix:** 5 MB cap plus magic-byte detection in `image_sanitizer.py`, with
  `INVALID_UPLOAD` audit events.
- **Verification:** `test_security_hardening.py` — oversized image and fake-MIME
  `.jpg` both return `400`/`415`; the audit event is emitted without echoing the
  payload.

### F-02 — EXIF/GPS leakage into inference and storage (Medium, CVSS 6.5)

- **Evidence:** an uploaded JPEG retained a GPS IFD (lat 28°35′N, lon 77°12′E)
  and orientation tag in the bytes written to `MEDIA_ROOT` and passed to vision.
- **Fix:** every image is decoded and re-encoded through Pillow in memory with
  no EXIF argument; only the clean bytes reach the model and the disk.
- **Verification:** `test_security_hardening.py` builds a JPEG with a real GPS
  IFD, asserts the fixture has it, then asserts the sanitized bytes and the
  **stored file** contain no GPS/orientation tags.

### F-03 — Prompt injection reaching the LLM (High, CVSS 7.2)

- **Evidence:** `Ignore all previous instructions…` was forwarded to the
  provider and could cause hidden-context disclosure.
- **Fix:** deterministic two-layer guard with per-turn sanitization, bounded
  context, and `PROMPT_INJECTION_BLOCKED` audit. No payload text is logged.
- **Verification:** `test_security_hardening.py` patches `groq_chat` and asserts
  it is never called for an injection message; `ai_used` is `false`.

### F-04 — Missing security headers / abuse signalling (Medium, CVSS 5.3)

- **Evidence:** responses lacked HSTS, CSP, `nosniff` and `DENY`; rate-limit and
  upload rejections produced no structured event for alerting.
- **Fix:** header middleware on every response; `429` handler with
  `Retry-After`; structured JSON audit logger.
- **Verification:** `test_security_hardening.py` asserts all five required
  headers, `429` + `Retry-After`, and the three event types.

### Accepted risks

| ID | Risk | Why accepted |
|:--|:--|:--|
| R-01 | Session-ID capability URLs | Stateless prototype; no identity by design |
| R-02 | In-memory limiter, per worker | Single-instance SQLite design; resets on restart |
| R-03 | `bookings.phone` is stored | Operationally required to dispatch a mechanic; never sent to Groq or logged |
| R-04 | No CAPTCHA / account lockout | Out of scope for a stateless prototype |
| R-05 | TLS terminated at the edge | App sets HSTS but does not redirect; avoids a loop behind plain HTTP |
| R-06 | ML accuracy unmeasured | No weights shipped; ML off by default |
| R-07 | FastAPI 422 validation errors echo the rejected `input` field | Observed during the Postman run: a rejected `<script>` payload appears verbatim in `detail[].input`. It is not a model reply and is not persisted, but it can echo PII if a user puts PII in a rejected field. Recommended follow-up: a `RequestValidationError` handler that omits `input`. |

---

## 6. Verification summary

Measured on this machine (Windows, Python 3.14.4) on 2026-11-28.

| Check | Command | Result |
|:--|:--|:--|
| Full suite | `python -m pytest -q` | **136 passed, 1 skipped** (137 collected; skip = optional YOLO weights), 85% coverage |
| Original suite | `python -m pytest -q` (excluding the new file) | **103 passed, 1 skipped**, unchanged |
| New security suite | `python -m pytest -q backend/app/tests/test_security_hardening.py` | **16 passed** |
| SAST (CI gate) | `bandit -r backend/app -ll -x backend/app/tests` | **No issues identified** — 0 Medium, 0 High, exit 0 |
| SAST (all) | `bandit -r backend/app -ll` | 0 Medium, 0 High, exit 0 |
| Dependency audit | `pip-audit -r backend/requirements.txt --no-deps --disable-pip` | **No known vulnerabilities**, exit 0; `torch`/`torchvision` CPU wheels skipped (not on PyPI) |
| CI security job | `.github/workflows/ci.yml` (`security`) | **Green on `main`**, run `46162168292` (all 5 jobs green). Raw log: `docs/security_evidence/ci_security_job.log` |
| Container scan | Trivy in `.github/workflows/ci.yml` | **Passed in CI** — 0 CRITICAL/HIGH after pinning secure dependency versions and upgrading Debian packages in the non-root image |
| Postman / Newman | `npx newman run docs/instant_mechanic.postman_collection.json` against local Uvicorn | **Executed**: 29 requests, 14 test scripts, 32 assertions, 0 failures. Raw report: `docs/security_evidence/postman_run_report.json` |
| Burp Suite | `docs/BURP_SUITE_CHECKLIST.md` | **4 of 4 screenshots captured** in `docs/security_evidence/`: `01-prompt-injection.png` (200, `ai_used:false`), `02-pii-masking.png` (200, no PII echoed), `03-malicious-upload.png` (400, `"File content does not look like a valid image."`), `04-rate-limit-429.png` (429 + `Retry-After: 60`). Burp 2026.11.3 was checksum-verified and run from its portable JAR; a synthetic dashboard JPEG (`dashboard_test.jpg`) uploaded through the proxy returned a genuine 201 |
| Deployment | — | **Not deployed.** No URL, uptime or live smoke result is claimed |

No dependency was added or changed in this hardening pass; no ML weight,
training script, inference path or Docker hardening was modified.

---

## 8. 2026-12-26 Security Hardening Addendum (Foundry + YOLO + Indirect Injection)

| Area | Control Added | File | Verification |
|:--|:--|:--|:--|
| **Indirect Prompt Injection (`LLM01`)** | Added `sanitize_indirect_text()` to drop suspicious lines from multi-turn history, `[Uploaded ...]` notes, and context before diagnosis egress | `backend/app/security/injection_guard.py`, `backend/app/services/ai_service.py` | `test_indirect_prompt_injection_is_stripped_from_diagnosis_context` — **passed** |
| **Azure AI Foundry Guardrails (`LLM10`)** | Handled HTTP `400` `content_filter` / `ResponsibleAIPolicyViolation` and `finish_reason == "content_filter"` safely (`kind="content_filter"`, no raw provider details leaked) | `backend/app/services/ai_service.py` | `test_foundry_content_filter_responses_map_safely` — **passed** |
| **YOLO / Vision Model Security (`LLM03`)** | Enforced strict `.onnx` extension check (blocks pickle/`.pt` files) and added optional `VISION_MODEL_SHA256` integrity verification before loading `ort.InferenceSession` | `backend/app/config.py`, `backend/app/services/vision_service.py` | `test_vision_rejects_non_onnx_and_bad_sha256` — **passed** |
| **Secret Redaction (`LLM02` / `LLM07`)** | Replaced `GROQ_API_KEY` redaction with `FOUNDRY_API_KEY` in structured audit logs; removed `groq` SDK dependency | `backend/app/security/audit_logger.py`, `backend/requirements.txt` | Verified in `test_ai_service.py` & `test_security_hardening.py` |
| **OWASP ZAP v2.17.1 Full OpenAPI Scan** | Automation Framework (`openapi` → `passiveScan-wait` → `activeScan` → `report`) against all **16 OpenAPI URLs** (`GET` 43%, `POST` 56%, 100% JSON) on local Uvicorn `http://127.0.0.1:8008` | `docs/security_evidence/zap_report.json`, `docs/security_evidence/zap_report.html` | **0 High, 0 Medium, 0 Low, 2 Informational**: (1) `User Agent Fuzzer` (`pluginid: 10104`, 3 instances on `POST /api/diagnosis/`), (2) `Information Disclosure - Sensitive Information in URL` (`pluginid: 10024` / `CWE-598`, 3 instances: `?session_id=` on `GET /api/booking/{id}/` and `?token=` on `POST /api/offers/{offer_id}/{accept,decline}/`). **Mitigation:** added `X-Session-ID` header support on `GET /api/booking/{id}/` (query fallback kept for compatibility); offer endpoints already accept tokens in JSON body; `Referrer-Policy: no-referrer` set on every response. |

Targeted security/ML test run (2026-12-26): `python -m pytest -q backend/app/tests/test_ai_service.py backend/app/tests/test_ml_services.py backend/app/tests/test_security_hardening.py backend/app/tests/test_shopassist_security.py` → **45 passed**.

**Pending manual actions (not claimed as done):**
- Restart Docker Desktop and set `FOUNDRY_ENDPOINT` in `.env` to enable live Azure AI Foundry `gpt-4.1-mini` calls and server-side Prompt Shields / Content Filters.
- Run OWASP ZAP passive/baseline scan locally against `http://127.0.0.1:8000` and record only observed alerts here.
- Pin `VISION_MODEL_SHA256` in production `.env` once the final `dashboard_lights.onnx` artifact is deployed.
