"""ML service tests. Remote HF models are mocked; no live calls, no torch."""
import logging
from pathlib import Path

import numpy as np
import pytest

from app.config import settings
from app.services import (
    calibration,
    onnx_service,
    preprocessing,
    vision_service,
)


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _configure_hf(monkeypatch):
    monkeypatch.setattr(settings, "HF_API_TOKEN", "test-token")
    monkeypatch.setattr(settings, "HF_VISION_MODEL_ID", "owner/yolo11-model")


@pytest.fixture(autouse=True)
def _clear_vision_cache():
    vision_service.reset_model_cache()
    yield
    vision_service.reset_model_cache()


def _image(tmp_path):
    path = tmp_path / "dashboard.jpg"
    path.write_bytes(b"fake-image-bytes")
    return path


def test_vision_unavailable_without_hf_config_returns_safe_fallback(monkeypatch):
    monkeypatch.setattr(settings, "HF_API_TOKEN", "")
    monkeypatch.setattr(settings, "HF_VISION_MODEL_ID", "")
    monkeypatch.setattr(vision_service, "_resolve_onnx_path", lambda: None)
    assert vision_service.is_available() is False
    assert vision_service.load_model() is None
    assert vision_service.detect_warning_lights("missing.jpg") == []


def test_reliable_thresholds_are_class_specific():
    assert vision_service.reliable_threshold_for("Braking System Issue") == 0.40
    assert vision_service.reliable_threshold_for("SRS-Airbag") == 0.40
    assert vision_service.reliable_threshold_for("Check Engine") == 0.50
    assert vision_service.reliable_threshold_for("Electronic Stability Problem -ESP-") == 0.50
    assert vision_service.reliable_threshold_for("Low Engine Oil Warning Light") == 0.50
    assert vision_service.is_reliable("Braking System Issue", 0.40) is True
    assert vision_service.is_reliable("Check Engine", 0.49) is False
    assert vision_service.is_reliable("Check Engine", 0.50) is True


def test_detect_sorts_and_marks_reliable(monkeypatch, tmp_path):
    _configure_hf(monkeypatch)
    monkeypatch.setattr(settings, "VISION_CONF", 0.25)
    calls = []

    def fake_post(url, headers=None, content=None, timeout=None):
        calls.append({"url": url, "headers": headers, "content": content})
        return _FakeResponse(
            [
                {"label": "Electronic Stability Problem -ESP-", "score": 0.62,
                 "box": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0}},
                {"label": "Check Engine", "score": 0.7104,
                 "box": {"xmin": 5.0, "ymin": 6.0, "xmax": 7.0, "ymax": 8.0}},
                {"label": "Low Engine Oil Warning Light", "score": 0.49,
                 "box": {"xmin": 9.0, "ymin": 10.0, "xmax": 11.0, "ymax": 12.0}},
                {"label": "SRS-Airbag", "score": 0.39,
                 "box": {"xmin": 17.0, "ymin": 18.0, "xmax": 19.0, "ymax": 20.0}},
                {"label": "Too Weak", "score": 0.10,
                 "box": {"xmin": 0.0, "ymin": 0.0, "xmax": 1.0, "ymax": 1.0}},
            ]
        )

    monkeypatch.setattr(vision_service.httpx, "post", fake_post)
    result = vision_service.detect_warning_lights(_image(tmp_path))

    assert [item["label"] for item in result] == [
        "Check Engine",
        "Electronic Stability Problem -ESP-",
        "Low Engine Oil Warning Light",
        "SRS-Airbag",
    ]
    assert [item["confidence"] for item in result] == [0.71, 0.62, 0.49, 0.39]
    reliable = {item["label"]: item["reliable"] for item in result}
    assert reliable["Check Engine"] is True
    assert reliable["Electronic Stability Problem -ESP-"] is True
    assert reliable["Low Engine Oil Warning Light"] is False
    assert reliable["SRS-Airbag"] is False
    assert result[0]["box"] == [5.0, 6.0, 7.0, 8.0]
    assert calls[0]["url"].endswith("/owner/yolo11-model")
    assert calls[0]["headers"]["Authorization"] == "Bearer test-token"
    assert calls[0]["content"] == b"fake-image-bytes"


def test_detect_http_error_returns_empty(monkeypatch, tmp_path, caplog):
    _configure_hf(monkeypatch)
    monkeypatch.setattr(
        vision_service.httpx, "post",
        lambda *a, **k: _FakeResponse({"error": "loading"}, status_code=503),
    )
    with caplog.at_level(logging.ERROR):
        assert vision_service.detect_warning_lights(_image(tmp_path)) == []
    assert "Vision inference failed" in caplog.text


def test_detect_exception_returns_empty(monkeypatch, tmp_path, caplog):
    _configure_hf(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("network exploded")

    monkeypatch.setattr(vision_service.httpx, "post", boom)
    with caplog.at_level(logging.ERROR):
        assert vision_service.detect_warning_lights(_image(tmp_path)) == []
    assert "Vision inference failed" in caplog.text
    assert "network exploded" not in caplog.text


def test_detect_local_onnx_in_container(monkeypatch, tmp_path):
    from PIL import Image

    onnx_path = tmp_path / "dashboard_lights.onnx"
    onnx_path.write_bytes(b"fake-onnx")
    image_path = tmp_path / "dash.jpg"
    Image.new("RGB", (640, 640), (25, 25, 25)).save(image_path)
    monkeypatch.setattr(settings, "VISION_CONF", 0.25)
    monkeypatch.setattr(vision_service, "_resolve_onnx_path", lambda: onnx_path)
    monkeypatch.setattr(vision_service, "_load_names", lambda p: {3: "Check Engine"})

    output = np.zeros((1, 14, 8400), dtype=np.float32)
    output[0, 0, 0], output[0, 1, 0] = 320.0, 320.0
    output[0, 2, 0], output[0, 3, 0] = 100.0, 80.0
    output[0, 7, 0] = 0.9  # class 3 (4 + 3) score

    class _Input:
        name = "images"

    class _FakeSession:
        def get_inputs(self):
            return [_Input()]

        def run(self, _outputs, _feed):
            return [output]

    monkeypatch.setattr(
        vision_service, "_load_onnx_session", lambda p: _FakeSession()
    )
    result = vision_service.detect_warning_lights(image_path)
    # Upload route passes an in-memory PIL image, not a path.
    assert vision_service.detect_warning_lights(Image.open(image_path)) == result
    assert result == [
        {
            "label": "Check Engine",
            "confidence": 0.9,
            "box": [270.0, 280.0, 370.0, 360.0],
            "reliable": True,
        }
    ]


def test_preprocess_and_quality_check_are_safe_on_missing_file():
    assert preprocessing.preprocess_for_inference("missing.jpg") == "missing.jpg"
    assert preprocessing.is_low_quality("missing.jpg") is False


def test_temperature_scaler_scale():
    scaler = calibration.TemperatureScaler(1.5)
    scaled = scaler.scale([1.0, 2.0, 3.0])
    assert np.allclose(scaled, np.array([1.0, 2.0, 3.0]) / 1.5)


def test_conformal_predictor():
    rng = np.random.default_rng(0)
    scores = rng.random(100)
    labels = [f"label_{index % 5}" for index in range(100)]
    predictor = calibration.ConformalPredictor(alpha=0.05)
    predictor.calibrate(scores, labels)
    result = predictor.predict_set(np.array([0.1, 0.5, 0.9]), ["a", "b", "c"])
    assert {
        "prediction_set",
        "set_size",
        "q_hat",
        "coverage_guarantee",
        "confident",
    } <= set(result)
    assert result["set_size"] == len(result["prediction_set"])
    assert result["coverage_guarantee"] == pytest.approx(0.95)


def test_calibration_routing_depends_on_set_size():
    payload = {"summary": "ml result"}
    assert calibration.route_prediction({"set_size": 1}, payload, "history") == (
        payload,
        "deterministic",
    )
    assert calibration.route_prediction({"set_size": 4}, payload, "history") == (
        None,
        "escalate_to_llm",
    )


def test_load_calibration_missing(tmp_path):
    assert calibration.load_calibration_params(tmp_path / "missing.json") is None


def test_vision_rejects_non_onnx_and_bad_sha256(monkeypatch, tmp_path):
    import hashlib

    pt_file = tmp_path / "dashboard_lights.pt"
    pt_file.write_bytes(b"pickle-bytes")
    monkeypatch.setattr(settings, "VISION_MODEL_PATH", str(pt_file))
    assert vision_service._resolve_onnx_path() is None

    onnx_file = tmp_path / "dashboard_lights.onnx"
    onnx_file.write_bytes(b"fake-onnx-weights")
    good_sha = hashlib.sha256(b"fake-onnx-weights").hexdigest()

    monkeypatch.setattr(settings, "VISION_MODEL_SHA256", "0" * 64)
    assert vision_service._verify_model_integrity(onnx_file) is False

    monkeypatch.setattr(settings, "VISION_MODEL_SHA256", good_sha)
    assert vision_service._verify_model_integrity(onnx_file) is True


def test_onnx_fallbacks_without_models():
    assert onnx_service.run_vision_onnx("missing.jpg") == {
        "detections": [],
        "count": 0,
        "labels": [],
        "analyzed": False,
    }
    result = onnx_service.run_nlp_onnx("engine noise", None)
    assert isinstance(result, np.ndarray)
    assert result.size == 0
