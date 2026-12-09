import io

import numpy as np
from PIL import Image

from tangguh.ml import predict_cnn


class FakeSession:
    def __init__(self, logits):
        self.logits = np.asarray([logits], dtype=np.float32)
        self.last_input = None

    def run(self, _outputs, inputs):
        self.last_input = next(iter(inputs.values()))
        return [self.logits]


def _image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (80, 50), (120, 130, 140)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _bundle(logits):
    session = FakeSession(logits)
    return {
        "session": session,
        "input_name": "image",
        "output_name": "logits",
        "classes": ["ringan", "sedang", "berat"],
        "size": 224,
        "mean": np.asarray([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3),
        "std": np.asarray([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3),
        "metadata": {"architecture": "MobileNetV2"},
    }, session


def test_predict_image_bytes_returns_three_class_recommendation(monkeypatch):
    bundle, session = _bundle([0.0, 2.5, 0.1])
    monkeypatch.setattr(predict_cnn, "_load", lambda: bundle)

    result = predict_cnn.predict_image_bytes(_image_bytes())

    assert result["status"] == "ok"
    assert result["label"] == "sedang"
    assert result["classes"] == ["ringan", "sedang", "berat"]
    assert 0.0 <= result["confidence"] <= 1.0
    assert session.last_input.shape == (1, 3, 224, 224)


def test_low_softmax_score_requires_manual_review(monkeypatch):
    bundle, _ = _bundle([0.0, 0.0, 0.0])
    monkeypatch.setattr(predict_cnn, "_load", lambda: bundle)

    result = predict_cnn.predict_image_bytes(_image_bytes())

    assert result["status"] == "tidak_yakin"
    assert result["confidence"] < predict_cnn.CONFIDENCE_MIN
    assert "manual" in result["note"].lower()


def test_invalid_image_is_rejected(monkeypatch):
    monkeypatch.setattr(predict_cnn, "_load", lambda: None)

    result = predict_cnn.predict_image_bytes(b"not-an-image")

    assert result["status"] == "error"
    assert result["label"] is None
