"""Remote DeBERTa symptom classifier via the Hugging Face Inference API.

The fine-tuned DeBERTa model is trained on Kaggle and hosted on Hugging
Face; this app only calls it over HTTPS (no local training/inference).
Until HF_API_TOKEN + HF_NLP_MODEL_ID are configured, every call returns an
empty, safe result and deterministic/Groq paths stay in charge.
"""
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Order must match the fine-tuned model's LABEL_N indices (dataset labels).
FAULT_LABELS = [
    "battery_electrical",
    "engine_overheating",
    "brake_system",
    "tyre_puncture",
    "fuel_system",
    "transmission_clutch",
    "engine_misfire",
    "oil_problem",
    "ac_cooling",
    "lights_wiring",
]

SERVICE_BY_FAULT = {
    "battery_electrical": "battery_jumpstart",
    "tyre_puncture": "flat_tyre",
    "fuel_system": "fuel_delivery",
    "engine_overheating": "towing",
}


def _fallback() -> dict:
    return {
        "predictions": [],
        "top_label": "",
        "confidence": 0.0,
        "analyzed": False,
    }


def _model_id() -> str:
    return (settings.HF_NLP_MODEL_ID or "").strip()


def is_available() -> bool:
    """True only when a HF token and DeBERTa model id are configured."""
    return bool((settings.HF_API_TOKEN or "").strip() and _model_id())


def load_classifier():
    """Return a sentinel when remote classification is configured, else None."""
    return True if is_available() else None


def _normalize_label(label: str) -> str:
    # Fine-tuned checkpoints exported with generic LABEL_N names.
    if label.startswith("LABEL_") and label[6:].isdigit():
        index = int(label[6:])
        if 0 <= index < len(FAULT_LABELS):
            return FAULT_LABELS[index]
    return label


def classify_symptoms(text: str, top_k: int = 3) -> dict:
    """Classify symptom text via the remote DeBERTa model; safe fallback."""
    if not is_available():
        return _fallback()

    url = f"{settings.HF_API_BASE.rstrip('/')}/{_model_id()}"
    headers = {"Authorization": f"Bearer {settings.HF_API_TOKEN.strip()}"}
    try:
        response = httpx.post(
            url,
            headers=headers,
            json={"inputs": (text or "")[:512]},
            timeout=settings.HF_TIMEOUT_S,
        )
        if response.status_code != 200:
            logger.warning("NLP inference failed: HTTP %s", response.status_code)
            return _fallback()
        raw = response.json()
    except Exception as exc:
        logger.warning("NLP inference failed: %s", type(exc).__name__)
        return _fallback()

    if isinstance(raw, dict):
        raw = [raw]
    if raw and isinstance(raw[0], list):
        raw = raw[0]
    predictions = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        try:
            score = float(item.get("score", 0.0))
        except (TypeError, ValueError):
            continue
        predictions.append(
            {"label": _normalize_label(str(item.get("label", ""))), "score": score}
        )
    predictions.sort(key=lambda item: item["score"], reverse=True)
    predictions = predictions[:top_k]
    if not predictions:
        return _fallback()
    return {
        "predictions": predictions,
        "top_label": predictions[0]["label"],
        "confidence": predictions[0]["score"],
        "analyzed": True,
    }


def map_fault_to_service(fault_label: str) -> str:
    return SERVICE_BY_FAULT.get(fault_label, "general_repair")
