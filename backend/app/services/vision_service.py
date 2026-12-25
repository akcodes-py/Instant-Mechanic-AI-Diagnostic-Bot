"""Dashboard warning-light detection: local ONNX YOLO11 first, HF API fallback.

The fine-tuned YOLO11 weights (``dashboard_lights.pt``) are exported to ONNX
and hosted inside the container via onnxruntime — no torch/ultralytics at
runtime. When no local ONNX model is configured, the same YOLO11 model can be
called through the Hugging Face Inference API instead. Every failure returns
an empty list; this module stays importable with only httpx/Pillow/numpy.
"""
import hashlib
import json
import logging
from pathlib import Path

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_RELIABLE_THRESHOLD = 0.40
WEAK_CLASS_THRESHOLD = 0.50
IMGSZ = 640
NMS_IOU = 0.5

# These classes had lower validation recall in the trained detector. Require a
# higher confidence before treating them as reliable. Labels come from the
# model; these markers only choose the confidence gate.
_WEAK_CLASS_MARKERS = (
    "electronic stability",
    "esp",
    "check engine",
    "low engine oil",
)

_session = None
_session_path: str | None = None


def reset_model_cache() -> None:
    """Drop the cached ONNX session (used by tests)."""
    global _session, _session_path
    _session = None
    _session_path = None


def _model_path() -> str:
    return (getattr(settings, "VISION_MODEL_PATH", "") or "").strip()


def _resolve_onnx_path() -> Path | None:
    raw = _model_path() or "models/dashboard_lights.onnx"
    # Model security: only accept ONNX format at runtime (never pickle/.pt).
    if Path(raw).suffix.lower() != ".onnx":
        logger.error("Vision model rejected: only .onnx files are permitted")
        return None
    try:
        p = Path(raw)
        if p.is_file() and p.stat().st_size > 0:
            return p
        backend_dir = Path(__file__).resolve().parents[2]
        for base in (backend_dir, backend_dir.parent):
            cand = base / raw
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
    except OSError:
        pass
    return None


def _verify_model_integrity(path: Path) -> bool:
    """Verify optional SHA-256 checksum before loading ONNX weights."""
    expected = (getattr(settings, "VISION_MODEL_SHA256", "") or "").strip().lower()
    if not expected:
        return True
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        logger.error("Vision model integrity check failed: unreadable file")
        return False
    actual = digest.hexdigest().lower()
    if actual != expected:
        logger.error("Vision model integrity check failed: SHA-256 mismatch")
        return False
    return True


def _hf_configured() -> bool:
    return bool(
        (settings.HF_API_TOKEN or "").strip()
        and (settings.HF_VISION_MODEL_ID or "").strip()
    )


def is_available() -> bool:
    """True when a local ONNX model file exists or HF remote vision is set."""
    return _resolve_onnx_path() is not None or _hf_configured()


def load_model():
    """Return a sentinel when any vision backend is available, else None."""
    return True if is_available() else None


def reliable_threshold_for(label: str) -> float:
    """Return the confidence gate for a model-provided class label."""
    text = (label or "").lower()
    if any(marker in text for marker in _WEAK_CLASS_MARKERS):
        return WEAK_CLASS_THRESHOLD
    return DEFAULT_RELIABLE_THRESHOLD


def is_reliable(label: str, confidence: float) -> bool:
    """Apply the per-class confidence gate (inclusive)."""
    try:
        value = float(confidence)
    except (TypeError, ValueError):
        return False
    return value >= reliable_threshold_for(label)


def _load_names(onnx_path: Path) -> dict[int, str]:
    names_file = onnx_path.with_name(
        onnx_path.stem.rsplit(".", 1)[0] + ".names.json"
    )
    try:
        data = json.loads(names_file.read_text(encoding="utf-8"))
        return {int(k): str(v) for k, v in data.items()}
    except Exception:
        return {}


def _load_onnx_session(path: Path):
    global _session, _session_path
    key = str(path)
    if _session is not None and _session_path == key:
        return _session
    if not _verify_model_integrity(path):
        return None
    import onnxruntime as ort

    _session = ort.InferenceSession(
        key, providers=["CPUExecutionProvider"]
    )
    _session_path = key
    return _session


def _iou(a, b) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _nms(detections: list[dict]) -> list[dict]:
    kept: list[dict] = []
    for det in sorted(detections, key=lambda d: d["confidence"], reverse=True):
        if any(
            det["label"] == other["label"]
            and _iou(det["box"], other["box"]) > NMS_IOU
            for other in kept
        ):
            continue
        kept.append(det)
    return kept


def _detect_local_onnx(image_path) -> list[dict] | None:
    """Run the in-container ONNX YOLO11. None = not configured/failed."""
    onnx_path = _resolve_onnx_path()
    if onnx_path is None:
        return None
    try:
        import numpy as np
        from PIL import Image

        if hasattr(image_path, "convert") and hasattr(image_path, "size"):
            image = image_path.convert("RGB")
        else:
            path = Path(image_path)
            if not path.is_file():
                return None
            image = Image.open(path).convert("RGB")
        width, height = image.size
        scale = min(IMGSZ / width, IMGSZ / height)
        new_w, new_h = round(width * scale), round(height * scale)
        resized = image.resize((new_w, new_h))
        canvas = Image.new("RGB", (IMGSZ, IMGSZ), (114, 114, 114))
        pad_x, pad_y = (IMGSZ - new_w) // 2, (IMGSZ - new_h) // 2
        canvas.paste(resized, (pad_x, pad_y))
        blob = np.transpose(
            np.asarray(canvas, dtype=np.float32) / 255.0, (2, 0, 1)
        )[None, ...]

        session = _load_onnx_session(onnx_path)
        input_name = session.get_inputs()[0].name
        output = np.asarray(session.run(None, {input_name: blob})[0], dtype=float)
        if output.ndim == 3:
            output = output[0]
        if output.ndim != 2:
            return None
        # Ultralytics ONNX: (4 + num_classes, 8400); accept transposed too.
        if output.shape[0] < output.shape[1] and output.shape[0] <= 128:
            output = output.T
        if output.shape[1] < 5:
            return None

        names = _load_names(onnx_path)
        scores = output[:, 4:]
        class_ids = np.argmax(scores, axis=1)
        confidences = scores[np.arange(len(output)), class_ids]
        threshold = float(settings.VISION_CONF)
        detections: list[dict] = []
        for index in np.where(confidences >= threshold)[0]:
            cx, cy, w, h = output[index, :4]
            x1 = (cx - w / 2 - pad_x) / scale
            y1 = (cy - h / 2 - pad_y) / scale
            x2 = (cx + w / 2 - pad_x) / scale
            y2 = (cy + h / 2 - pad_y) / scale
            box = [
                round(min(max(float(x1), 0.0), float(width)), 3),
                round(min(max(float(y1), 0.0), float(height)), 3),
                round(min(max(float(x2), 0.0), float(width)), 3),
                round(min(max(float(y2), 0.0), float(height)), 3),
            ]
            class_id = int(class_ids[index])
            label = names.get(class_id, str(class_id))
            confidence = float(confidences[index])
            detections.append(
                {
                    "label": label,
                    "confidence": round(confidence, 3),
                    "box": box,
                    "reliable": is_reliable(label, confidence),
                }
            )
        detections = _nms(detections)
        detections.sort(key=lambda item: item["confidence"], reverse=True)
        return detections
    except Exception as exc:
        # Do not log the model path or raw provider error text.
        logger.error("Local ONNX vision failed: %s", type(exc).__name__)
        return None


def _read_image_bytes(image_path) -> bytes | None:
    if isinstance(image_path, (bytes, bytearray)):
        return bytes(image_path)
    if hasattr(image_path, "convert") and hasattr(image_path, "save"):
        try:
            import io

            buffer = io.BytesIO()
            image_path.convert("RGB").save(buffer, format="JPEG")
            return buffer.getvalue()
        except Exception:
            return None
    try:
        path = Path(image_path)
        if path.is_file():
            return path.read_bytes()
    except (TypeError, ValueError, OSError):
        pass
    return None


def _detect_hf(image_path) -> list[dict]:
    """Call the remote YOLO11 model on Hugging Face; [] on any failure."""
    if not _hf_configured():
        return []
    image_bytes = _read_image_bytes(image_path)
    if not image_bytes:
        logger.error("Vision inference skipped: input not readable")
        return []

    url = f"{settings.HF_API_BASE.rstrip('/')}/{settings.HF_VISION_MODEL_ID.strip()}"
    headers = {"Authorization": f"Bearer {settings.HF_API_TOKEN.strip()}"}
    try:
        response = httpx.post(
            url,
            headers=headers,
            content=image_bytes,
            timeout=settings.HF_TIMEOUT_S,
        )
        if response.status_code != 200:
            logger.error("Vision inference failed: HTTP %s", response.status_code)
            return []
        raw = response.json()
    except Exception as exc:
        logger.error("Vision inference failed: %s", type(exc).__name__)
        return []

    detections: list[dict] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        try:
            confidence = float(item.get("score", 0.0))
        except (TypeError, ValueError):
            continue
        if confidence < float(settings.VISION_CONF):
            continue
        label = str(item.get("label", ""))
        box = item.get("box") or {}
        try:
            coords = [
                float(box.get("xmin", 0.0)),
                float(box.get("ymin", 0.0)),
                float(box.get("xmax", 0.0)),
                float(box.get("ymax", 0.0)),
            ]
        except (TypeError, ValueError, AttributeError):
            coords = [0.0, 0.0, 0.0, 0.0]
        detections.append(
            {
                "label": label,
                "confidence": round(confidence, 3),
                "box": coords,
                "reliable": is_reliable(label, confidence),
            }
        )
    detections.sort(key=lambda item: item["confidence"], reverse=True)
    return detections


def detect_warning_lights(image_path: str | Path) -> list[dict]:
    """Detect warning lights: local ONNX YOLO11 first, HF API fallback.

    Each detection contains ``label``, ``confidence`` (3 decimals), ``box``
    (x1, y1, x2, y2) and ``reliable``. No backend configured, a missing
    image, or any inference/API error returns an empty list rather than
    raising into the upload request.
    """
    local = _detect_local_onnx(image_path)
    if local is not None:
        return local
    return _detect_hf(image_path)
