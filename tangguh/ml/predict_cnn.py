"""CNN inference for TANGGUH.AI using ONNX Runtime.

Supports the legacy PyTorch ONNX contract and the Keras MobileNetV2 export:
NHWC 160x256 RGB pixels, internal rescaling, Softmax output, horizontal-flip TTA.
"""
from __future__ import annotations

import io
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .. import config

MODEL_NAME = "CNN MobileNetV2 Solok V3 (ONNX)"
DEFAULT_SIZE = 224
DEFAULT_MEAN = (0.485, 0.456, 0.406)
DEFAULT_STD = (0.229, 0.224, 0.225)
CONFIDENCE_MIN = 0.60  # Review threshold only; Softmax is not calibrated.
EXPECTED_CLASSES = {"ringan", "sedang", "berat"}


def _positive_int(value, fallback):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


@lru_cache(maxsize=1)
def _load():
    model_path = Path(getattr(
        config, "CNN_MODEL_PATH",
        config.MODEL_DIR / "solok_v3_keras_onnx" / "damage_kerusakan_rumah.onnx"
    ))
    if not model_path.is_file():
        return None

    try:
        import onnxruntime as ort

        classes_path = Path(getattr(config, "CNN_CLASSES_PATH", model_path.parent / "classes.json"))
        metadata_path = Path(getattr(config, "CNN_METADATA_PATH", model_path.parent / "metadata.json"))
        classes = json.loads(classes_path.read_text(encoding="utf-8"))
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(classes, list) or len(classes) != 3 or set(classes) != EXPECTED_CLASSES:
            return None

        preprocessing = metadata.get("preprocessing") or {}
        resize = preprocessing.get("resize") or {}
        shape = metadata.get("input_shape")
        if isinstance(shape, (list, tuple)) and len(shape) == 4:
            layout = str(metadata.get("input_layout", "NHWC")).upper()
            if layout == "NHWC":
                height, width = _positive_int(shape[1], DEFAULT_SIZE), _positive_int(shape[2], DEFAULT_SIZE)
            elif layout == "NCHW":
                height, width = _positive_int(shape[2], DEFAULT_SIZE), _positive_int(shape[3], DEFAULT_SIZE)
            else:
                return None
        else:
            layout = str(metadata.get("input_layout", "NCHW")).upper()
            size = _positive_int(metadata.get("input_size"), DEFAULT_SIZE)
            height = _positive_int(resize.get("height"), size)
            width = _positive_int(resize.get("width"), size)
            if layout not in {"NHWC", "NCHW"}:
                return None

        normalization = metadata.get("normalization") or {}
        if "normalization_mode" in preprocessing:
            norm_mode = str(preprocessing["normalization_mode"]).lower()
        else:
            norm_mode = "imagenet_external" if normalization else "none"
        mean = np.asarray(normalization.get("mean", DEFAULT_MEAN), dtype=np.float32)
        std = np.asarray(normalization.get("std", DEFAULT_STD), dtype=np.float32)
        if norm_mode == "imagenet_external":
            if mean.shape != (3,) or std.shape != (3,) or np.any(std <= 0):
                return None
        elif norm_mode == "none":
            mean = np.asarray(DEFAULT_MEAN, dtype=np.float32)
            std = np.asarray(DEFAULT_STD, dtype=np.float32)
        else:
            return None

        output_activation = str(metadata.get("output_activation", "logits")).lower()
        if output_activation not in {"logits", "softmax"}:
            return None
        tta = metadata.get("test_time_augmentation", "none")
        tta_mode = str(tta.get("mode", "none") if isinstance(tta, dict) else tta).lower()
        if tta_mode not in {"none", "horizontal_flip_average"}:
            return None
        resize_method = str(resize.get(
            "method", "square_pad" if not isinstance(shape, (list, tuple)) else "tf_bilinear"
        )).lower()
        if resize_method not in {"square_pad", "tf_bilinear", "bilinear", "pillow_bilinear"}:
            return None

        session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1 or len(inputs[0].shape) != 4:
            return None
        graph_shape = inputs[0].shape
        if layout == "NHWC" and graph_shape[-1] not in (3, "3", None, "None"):
            return None
        if layout == "NCHW" and graph_shape[1] not in (3, "3", None, "None"):
            return None

        return {
            "session": session,
            "input_name": inputs[0].name,
            "output_name": outputs[0].name,
            "classes": classes,
            "height": height,
            "width": width,
            "layout": layout,
            "normalization_mode": norm_mode,
            "mean": mean.reshape(1, 1, 3),
            "std": std.reshape(1, 1, 3),
            "resize_method": resize_method,
            "output_activation": output_activation,
            "tta_mode": tta_mode,
            "metadata": metadata,
            "model_name": str(metadata.get("model_name", MODEL_NAME)),
        }
    except Exception:
        # Missing or incompatible artifacts must fall back to manual assessment.
        return None


def model_available() -> bool:
    return _load() is not None


def get_model_info() -> dict:
    loaded = _load()
    if loaded is None:
        return {"status": "unavailable", "name": MODEL_NAME, "classes": []}
    return {
        "status": "ready",
        "name": loaded["model_name"],
        "architecture": loaded["metadata"].get("architecture", "CNN"),
        "classes": loaded["classes"],
        "class_count": 3,
        "input_size": [loaded["height"], loaded["width"]],
        "input_layout": loaded["layout"],
        "output_activation": loaded["output_activation"],
        "test_time_augmentation": loaded["tta_mode"],
        "runtime": "ONNX Runtime CPU",
    }


def _unavailable(note: str, status: str = "model_tidak_tersedia") -> dict:
    return {
        "status": status, "label": None, "confidence": None, "probs": {},
        "classes": [], "note": note, "model_name": MODEL_NAME,
    }


def _resize_tf_bilinear(image: Image.Image, height: int, width: int) -> np.ndarray:
    """Match tf.image.resize bilinear half-pixel sampling (antialias=False)."""
    source = np.asarray(image.convert("RGB"), dtype=np.float32)
    in_h, in_w = source.shape[:2]
    if (in_h, in_w) == (height, width):
        return source
    y = (np.arange(height, dtype=np.float32) + 0.5) * (in_h / height) - 0.5
    x = (np.arange(width, dtype=np.float32) + 0.5) * (in_w / width) - 0.5
    y0_raw, x0_raw = np.floor(y).astype(np.int32), np.floor(x).astype(np.int32)
    wy, wx = (y - y0_raw).astype(np.float32), (x - x0_raw).astype(np.float32)
    y0, y1 = np.clip(y0_raw, 0, in_h - 1), np.clip(y0_raw + 1, 0, in_h - 1)
    x0, x1 = np.clip(x0_raw, 0, in_w - 1), np.clip(x0_raw + 1, 0, in_w - 1)
    top_left, top_right = source[y0[:, None], x0[None, :]], source[y0[:, None], x1[None, :]]
    bottom_left, bottom_right = source[y1[:, None], x0[None, :]], source[y1[:, None], x1[None, :]]
    wx, wy = wx[None, :, None], wy[:, None, None]
    top = top_left * (1.0 - wx) + top_right * wx
    bottom = bottom_left * (1.0 - wx) + bottom_right * wx
    return (top * (1.0 - wy) + bottom * wy).astype(np.float32)


def _preprocess(image: Image.Image, bundle: dict) -> np.ndarray:
    image = ImageOps.exif_transpose(image).convert("RGB")
    if bundle["resize_method"] == "square_pad":
        image = ImageOps.pad(
            image, (bundle["width"], bundle["height"]),
            method=Image.Resampling.LANCZOS, color=(128, 128, 128), centering=(0.5, 0.5)
        )
        array = np.asarray(image, dtype=np.float32) / 255.0
    elif bundle["resize_method"] in {"tf_bilinear", "bilinear"}:
        array = _resize_tf_bilinear(image, bundle["height"], bundle["width"])
    elif bundle["resize_method"] == "pillow_bilinear":
        image = image.resize((bundle["width"], bundle["height"]), resample=Image.Resampling.BILINEAR)
        array = np.asarray(image, dtype=np.float32)
    else:
        raise ValueError("Metode resize CNN tidak didukung.")

    if bundle["normalization_mode"] == "imagenet_external":
        if bundle["resize_method"] != "square_pad":
            array = array / 255.0
        array = (array - bundle["mean"]) / bundle["std"]
    elif bundle["normalization_mode"] != "none":
        raise ValueError("Mode normalisasi CNN tidak dikenal.")

    if bundle["layout"] == "NCHW":
        array = np.transpose(array, (2, 0, 1))
    return np.ascontiguousarray(array[None, ...], dtype=np.float32)


def _softmax(logits: np.ndarray) -> np.ndarray:
    logits = np.asarray(logits, dtype=np.float32).reshape(-1)
    if logits.size == 0 or not np.all(np.isfinite(logits)):
        raise ValueError("Output model tidak valid.")
    exp = np.exp(logits - np.max(logits))
    return exp / np.sum(exp)


def _probabilities(raw: np.ndarray, activation: str) -> np.ndarray:
    rows = np.asarray(raw, dtype=np.float32)
    if rows.ndim == 1:
        rows = rows.reshape(1, -1)
    elif rows.ndim > 2:
        rows = rows.reshape(rows.shape[0], -1)
    if rows.ndim != 2 or rows.shape[0] < 1 or not np.all(np.isfinite(rows)):
        raise ValueError("Output model tidak valid.")
    if activation == "logits":
        return np.stack([_softmax(row) for row in rows])
    if np.any(rows < -1e-5) or np.any(rows > 1.00001):
        raise ValueError("Output Softmax berada di luar rentang probabilitas.")
    rows = np.clip(rows, 0.0, 1.0)
    sums = rows.sum(axis=1, keepdims=True)
    if np.any(sums <= 0):
        raise ValueError("Jumlah probabilitas model tidak valid.")
    return rows / sums


def _run_model(tensor: np.ndarray, bundle: dict) -> np.ndarray:
    if bundle["tta_mode"] == "horizontal_flip_average":
        axis = 2 if bundle["layout"] == "NHWC" else 3
        flipped = np.flip(tensor, axis=axis).copy()
        batch = np.concatenate([tensor, flipped], axis=0)
    else:
        batch = tensor
    raw = bundle["session"].run(
        [bundle["output_name"]], {bundle["input_name"]: batch}
    )[0]
    probabilities = _probabilities(raw, bundle["output_activation"])
    if probabilities.shape[0] != batch.shape[0]:
        raise ValueError("Jumlah output model tidak cocok dengan batch inference.")
    if bundle["tta_mode"] == "horizontal_flip_average":
        return (probabilities[0] + probabilities[1]) / 2.0
    return probabilities[0]


def predict_image_bytes(data: bytes | bytearray | None) -> dict:
    if not data:
        return _unavailable("Data foto kosong.", status="error")
    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except Exception:
        return _unavailable("File foto tidak valid atau rusak.", status="error")

    bundle = _load()
    if bundle is None:
        return _unavailable(
            "Model CNN belum terpasang. Klasifikasi perlu dilakukan manual oleh petugas."
        )
    try:
        probabilities = _run_model(_preprocess(image, bundle), bundle)
        if len(probabilities) != len(bundle["classes"]):
            raise ValueError("Jumlah output model tidak sesuai dengan daftar kelas.")
        index = int(np.argmax(probabilities))
        label, confidence = bundle["classes"][index], float(probabilities[index])
        status = "ok" if confidence >= CONFIDENCE_MIN else "tidak_yakin"
        note = (
            "Rekomendasi awal CNN MobileNetV2 berdasarkan tiga kelas dataset Solok V3. "
            "Skor Softmax adalah tingkat keyakinan internal model, bukan probabilitas "
            "terkalibrasi atau penetapan resmi kondisi bangunan. Keputusan akhir tetap "
            "dilakukan verifikator."
        )
        if bundle["tta_mode"] == "horizontal_flip_average":
            note += " Prediksi merupakan rata-rata foto asli dan flip horizontal."
        if status == "tidak_yakin":
            note += " Skor di bawah ambang tinjauan sementara 60%; foto wajib diperiksa manual."
        return {
            "status": status, "label": label, "confidence": confidence,
            "probs": {name: float(value) for name, value in zip(bundle["classes"], probabilities)},
            "classes": bundle["classes"], "note": note, "model_name": bundle["model_name"],
        }
    except Exception as exc:
        return _unavailable(
            f"Gagal memproses prediksi CNN ({type(exc).__name__}).", status="error"
        )


def predict_image(path) -> dict:
    if not path or not Path(path).is_file():
        return _unavailable("File foto tidak ditemukan.", status="error")
    try:
        data = Path(path).read_bytes()
    except Exception:
        return _unavailable("File foto tidak dapat dibaca.", status="error")
    return predict_image_bytes(data)
