"""CNN inference for TANGGUH.AI using a compact ONNX MobileNetV2 model."""
from __future__ import annotations

import io
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .. import config

MODEL_NAME = "CNN Solok V3 (ONNX)"
DEFAULT_SIZE = 224
DEFAULT_MEAN = (0.485, 0.456, 0.406)
DEFAULT_STD = (0.229, 0.224, 0.225)
# Operational review flag only; softmax scores are not calibrated probabilities.
CONFIDENCE_MIN = 0.60


@lru_cache(maxsize=1)
def _load():
    """Load the exported ONNX model once per server worker."""
    model_path = Path(getattr(
        config, "CNN_MODEL_PATH",
        config.MODEL_DIR / "solok_v3_cnn_v2" / "damage_cnn_best.onnx"
    ))
    if not model_path.is_file():
        return None

    try:
        import onnxruntime as ort

        classes_path = Path(getattr(
            config, "CNN_CLASSES_PATH",
            model_path.parent / "classes.json"
        ))
        metadata_path = Path(getattr(
            config, "CNN_METADATA_PATH",
            model_path.parent / "metadata.json"
        ))
        classes = json.loads(classes_path.read_text(encoding="utf-8"))
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(classes, list) or len(classes) != 3:
            return None
        if set(classes) != {"ringan", "sedang", "berat"}:
            return None

        session = ort.InferenceSession(
            str(model_path),
            providers=["CPUExecutionProvider"],
        )
        inputs = session.get_inputs()
        outputs = session.get_outputs()
        if not inputs or not outputs:
            return None

        size = int(metadata.get("input_size", DEFAULT_SIZE))
        norm = metadata.get("normalization", {})
        mean = np.asarray(norm.get("mean", DEFAULT_MEAN), dtype=np.float32)
        std = np.asarray(norm.get("std", DEFAULT_STD), dtype=np.float32)
        if mean.shape != (3,) or std.shape != (3,) or np.any(std <= 0):
            return None

        return {
            "session": session,
            "input_name": inputs[0].name,
            "output_name": outputs[0].name,
            "classes": classes,
            "size": size,
            "mean": mean.reshape(1, 1, 3),
            "std": std.reshape(1, 1, 3),
            "metadata": metadata,
            "model_name": str(metadata.get("model_name", MODEL_NAME)),
        }
    except Exception:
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
        "class_count": len(loaded["classes"]),
        "input_size": loaded["size"],
        "runtime": "ONNX Runtime CPU",
    }


def _unavailable(note: str, status: str = "model_tidak_tersedia") -> dict:
    return {
        "status": status,
        "label": None,
        "confidence": None,
        "probs": {},
        "classes": [],
        "note": note,
        "model_name": MODEL_NAME,
    }


def _preprocess(image: Image.Image, bundle: dict) -> np.ndarray:
    image = ImageOps.exif_transpose(image).convert("RGB")
    image = ImageOps.pad(
        image,
        (bundle["size"], bundle["size"]),
        method=Image.Resampling.LANCZOS,
        color=(128, 128, 128),
        centering=(0.5, 0.5),
    )
    array = np.asarray(image, dtype=np.float32) / 255.0
    array = (array - bundle["mean"]) / bundle["std"]
    return np.transpose(array, (2, 0, 1))[None, ...].astype(np.float32)


def _softmax(logits: np.ndarray) -> np.ndarray:
    logits = np.asarray(logits, dtype=np.float32).reshape(-1)
    if logits.size == 0 or not np.all(np.isfinite(logits)):
        raise ValueError("Output model tidak valid.")
    shifted = logits - np.max(logits)
    exp = np.exp(shifted)
    return exp / np.sum(exp)


def predict_image_bytes(data: bytes | bytearray | None) -> dict:
    """Predict from uploaded bytes, including photos loaded from cloud storage."""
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
        tensor = _preprocess(image, bundle)
        raw = bundle["session"].run(
            [bundle["output_name"]],
            {bundle["input_name"]: tensor},
        )[0]
        logits = np.asarray(raw)
        if logits.ndim == 2:
            logits = logits[0]
        probabilities = _softmax(logits)
        if len(probabilities) != len(bundle["classes"]):
            raise ValueError("Jumlah output model tidak sesuai dengan daftar kelas.")

        index = int(np.argmax(probabilities))
        classes = bundle["classes"]
        label = classes[index]
        confidence = float(probabilities[index])
        status = "ok" if confidence >= CONFIDENCE_MIN else "tidak_yakin"
        note = (
            "Rekomendasi awal CNN berdasarkan tiga kelas dataset Solok V3. "
            "Skor softmax adalah tingkat keyakinan internal model, bukan probabilitas "
            "terkalibrasi atau penetapan resmi kondisi bangunan. Verifikator tetap "
            "menetapkan keputusan akhir."
        )
        if status == "tidak_yakin":
            note += " Skor di bawah ambang tinjauan sementara 60%; foto wajib diperiksa manual."
        return {
            "status": status,
            "label": label,
            "confidence": confidence,
            "probs": {name: float(value) for name, value in zip(classes, probabilities)},
            "classes": classes,
            "note": note,
            "model_name": bundle["model_name"],
        }
    except Exception as exc:
        return _unavailable(
            f"Gagal memproses prediksi CNN ({type(exc).__name__}).",
            status="error",
        )


def predict_image(path) -> dict:
    if not path or not Path(path).is_file():
        return _unavailable("File foto tidak ditemukan.", status="error")
    try:
        data = Path(path).read_bytes()
    except Exception:
        return _unavailable("File foto tidak dapat dibaca.", status="error")
    return predict_image_bytes(data)
