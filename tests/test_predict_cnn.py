import io
import numpy as np
from PIL import Image
from tangguh.ml import predict_cnn


class FakeSession:
    def __init__(self, output):
        self.output = np.asarray(output, dtype=np.float32)
        self.last_input = None

    def run(self, _outputs, inputs):
        self.last_input = next(iter(inputs.values()))
        if self.output.ndim == 1:
            return [np.repeat(self.output[None, :], self.last_input.shape[0], axis=0)]
        return [self.output]


def _image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (80, 50), (120, 130, 140)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _legacy_bundle(logits):
    session = FakeSession(logits)
    return {
        "session": session, "input_name": "image", "output_name": "logits",
        "classes": ["ringan", "sedang", "berat"], "height": 224, "width": 224,
        "layout": "NCHW", "normalization_mode": "imagenet_external",
        "mean": np.asarray([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3),
        "std": np.asarray([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3),
        "resize_method": "square_pad", "output_activation": "logits", "tta_mode": "none",
        "metadata": {"architecture": "MobileNetV2"}, "model_name": "Legacy CNN ONNX",
    }, session


def _keras_bundle(output):
    session = FakeSession(output)
    return {
        "session": session, "input_name": "images", "output_name": "probabilities",
        "classes": ["ringan", "sedang", "berat"], "height": 160, "width": 256,
        "layout": "NHWC", "normalization_mode": "none",
        "mean": np.zeros((1, 1, 3), dtype=np.float32),
        "std": np.ones((1, 1, 3), dtype=np.float32),
        "resize_method": "tf_bilinear", "output_activation": "softmax",
        "tta_mode": "horizontal_flip_average", "metadata": {"architecture": "MobileNetV2"},
        "model_name": "Keras MobileNetV2 ONNX",
    }, session


def test_legacy_logits_contract_still_works(monkeypatch):
    bundle, session = _legacy_bundle([0.0, 2.5, 0.1])
    monkeypatch.setattr(predict_cnn, "_load", lambda: bundle)
    result = predict_cnn.predict_image_bytes(_image_bytes())
    assert result["status"] == "ok"
    assert result["label"] == "sedang"
    assert result["classes"] == ["ringan", "sedang", "berat"]
    assert 0.0 <= result["confidence"] <= 1.0
    assert session.last_input.shape == (1, 3, 224, 224)


def test_keras_nhwc_internal_rescaling_and_tta(monkeypatch):
    bundle, session = _keras_bundle([[0.10, 0.80, 0.10], [0.20, 0.70, 0.10]])
    monkeypatch.setattr(predict_cnn, "_load", lambda: bundle)
    result = predict_cnn.predict_image_bytes(_image_bytes())
    assert result["status"] == "ok"
    assert result["label"] == "sedang"
    assert np.isclose(result["confidence"], 0.75, atol=1e-6)
    assert session.last_input.shape == (2, 160, 256, 3)
    assert session.last_input.dtype == np.float32
    assert session.last_input.min() >= 0.0
    assert session.last_input.max() <= 255.0


def test_keras_low_softmax_score_requires_manual_review(monkeypatch):
    bundle, _ = _keras_bundle([[0.34, 0.33, 0.33], [0.33, 0.34, 0.33]])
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


def test_keras_resize_matches_constant_pixel_field():
    image = Image.new("RGB", (13, 7), (17, 91, 203))
    resized = predict_cnn._resize_tf_bilinear(image, 160, 256)
    assert resized.shape == (160, 256, 3)
    assert resized.dtype == np.float32
    assert np.allclose(resized, np.asarray([17, 91, 203], dtype=np.float32), atol=1e-5)


def test_softmax_output_is_not_softmaxed_twice():
    expected = np.asarray([[0.80, 0.15, 0.05]], dtype=np.float32)
    actual = predict_cnn._probabilities(expected, "softmax")
    assert np.allclose(actual, expected, atol=1e-7)


def test_packaged_keras_onnx_metadata_contract():
    import json
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[1]
    artifact_dir = repo_root / "models" / "solok_v3_keras_onnx"

    classes = json.loads((artifact_dir / "classes.json").read_text(encoding="utf-8"))
    metadata = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))

    assert classes == ["ringan", "sedang", "berat"]
    assert metadata["input_shape"] == [None, 160, 256, 3]
    assert metadata["input_layout"] == "NHWC"
    assert metadata["color_order"] == "RGB"
    assert metadata["input_dtype"] == "float32"
    assert metadata["pixel_range"] == [0, 255]
    assert metadata["preprocessing"]["normalization_mode"] == "none"
    assert metadata["preprocessing"]["model_internal_rescaling"] == "x / 127.5 - 1"
    assert metadata["output_activation"] == "softmax"
    assert metadata["class_order"] == classes
    assert metadata["test_time_augmentation"] == "none"

