"""Utilitas validasi multi-foto, deduplikasi hash, dan agregasi hasil AI."""
from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path
from typing import Iterable

from PIL import Image
from werkzeug.utils import secure_filename

from . import config

MIN_PHOTOS = 1
MAX_PHOTOS = 4
MAX_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MB per foto
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}

# Urutan tingkat keparahan kerusakan (konservatif: kelas terparah menang)
SEVERITY_RANK = {
    "ringan": 1,
    "sedang": 2,
    "sedang_berat": 3,
    "berat": 4,
    "hanyut": 5,
}


def compute_bytes_hash(data: bytes) -> str:
    """Hitung hash SHA-256 isi file foto."""
    return hashlib.sha256(data).hexdigest()


def compute_file_hash(path: Path) -> str:
    """Hitung hash SHA-256 dari file di disk (kembalikan '' bila tidak ada)."""
    try:
        if path and path.is_file():
            return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        pass
    return ""


def validate_photo_uploads(
    uploaded_files: Iterable,
    existing_photos: list[dict] | None = None,
    upload_dir: Path | None = None,
    require_min: bool = True,
    max_photos: int = MAX_PHOTOS,
    max_bytes: int = MAX_PHOTO_BYTES,
) -> tuple[list[dict], str | None]:
    """Validasi seluruh unggahan foto secara atomik di sisi server.

    Mengembalikan (daftar_foto_baru_valid, pesan_error).
    Jika pesan_error tidak None, tidak ada foto baru yang boleh disimpan.
    Tiap item valid: {"bytes", "ext", "hash", "original_name"}.
    """
    existing_photos = existing_photos or []
    up_dir = upload_dir or config.UPLOAD_DIR

    files = [f for f in uploaded_files if f and getattr(f, "filename", None) and f.filename.strip()]
    total_count = len(existing_photos) + len(files)

    if total_count > max_photos:
        return [], (
            f"Maksimal {max_photos} foto per laporan. Saat ini tersimpan {len(existing_photos)} foto "
            f"dan Anda mengunggah {len(files)} foto baru (total {total_count})."
        )

    if require_min and total_count < MIN_PHOTOS:
        return [], f"Unggah minimal {MIN_PHOTOS} foto kerusakan bangunan (maksimal {max_photos} foto)."

    # Kumpulkan hash foto yang sudah tersimpan di draft
    seen_hashes: set[str] = set()
    for ep in existing_photos:
        h = (ep.get("file_hash") or "").strip()
        if not h and ep.get("filename"):
            h = compute_file_hash(up_dir / ep["filename"])
        if h:
            seen_hashes.add(h)

    validated: list[dict] = []
    for idx, f in enumerate(files, start=1):
        orig_name = Path(f.filename).name
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_EXT:
            return [], f"Format foto ke-{idx} ('{orig_name}') tidak didukung. Gunakan JPG, PNG, atau WebP."

        try:
            f.stream.seek(0)
        except Exception:
            pass
        raw = f.read()

        if not raw:
            return [], f"File foto ke-{idx} ('{orig_name}') kosong."
        if len(raw) > max_bytes:
            mb = len(raw) / (1024 * 1024)
            limit_mb = max_bytes / (1024 * 1024)
            return [], (
                f"Ukuran foto ke-{idx} ('{orig_name}', {mb:.1f} MB) melebihi batas maksimal "
                f"{limit_mb:.0f} MB per foto."
            )

        # Validasi isi gambar sebenarnya menggunakan Pillow (bukan hanya ekstensi)
        try:
            img = Image.open(io.BytesIO(raw))
            img.verify()
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_PIL_FORMATS:
                return [], f"Isi file '{orig_name}' bukan gambar JPG, PNG, atau WebP yang valid."
            # Pastikan data piksel dapat didekode tanpa error
            img_check = Image.open(io.BytesIO(raw))
            img_check.load()
            w, h_px = img_check.size
            if w <= 0 or h_px <= 0:
                return [], f"Dimensi gambar '{orig_name}' tidak valid."
        except Exception:
            return [], f"File '{orig_name}' bukan gambar valid (rusak atau bukan file gambar)."

        file_hash = compute_bytes_hash(raw)
        if file_hash in seen_hashes:
            return [], (
                f"Foto duplikat terdeteksi ('{orig_name}'): foto yang persis sama tidak boleh "
                "diunggah lebih dari satu kali dalam laporan yang sama."
            )
        seen_hashes.add(file_hash)

        validated.append({
            "bytes": raw,
            "ext": ext,
            "hash": file_hash,
            "original_name": orig_name,
        })

    return validated, None


def save_validated_photos(validated_photos: list[dict], upload_dir: Path | None = None) -> list[dict]:
    """Menulis daftar foto yang sudah lolos validasi ke disk."""
    up_dir = upload_dir or config.UPLOAD_DIR
    up_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for item in validated_photos:
        filename = secure_filename(f"{uuid.uuid4().hex}{item['ext']}")
        (up_dir / filename).write_bytes(item["bytes"])
        saved.append({
            "filename": filename,
            "hash": item["hash"],
            "original_name": item["original_name"],
        })
    return saved


def aggregate_ai_results(photo_results: list[dict], conf_min: float = 0.60) -> dict:
    """Menggabungkan hasil klasifikasi AI dari beberapa foto secara konservatif.

    Aturan:
    1. Ambil kelas PALING PARAH di antara foto yang confidence-nya >= conf_min (status == 'ok').
    2. Jika tidak ada foto yang yakin, tandai tidak_yakin=True (isu AI_TIDAK_YAKIN).
    3. Jika foto-foto yang yakin menghasilkan label yang saling bertentangan
       (mis. 'ringan' dan 'sedang_berat'/'berat'), tandai tidak_konsisten=True
       untuk memicu peringatan FOTO_TIDAK_KONSISTEN.
    """
    valid = [
        r for r in (photo_results or [])
        if r and r.get("label") is not None and r.get("status") in ("ok", "tidak_yakin")
    ]
    if not valid:
        return {
            "kerusakan_ai": None,
            "ai_confidence": None,
            "tidak_yakin": False,
            "tidak_konsisten": False,
            "labels_found": [],
        }

    confident = [
        r for r in valid
        if r.get("status") == "ok"
        and (r.get("confidence") is None or float(r["confidence"]) >= conf_min)
    ]

    if confident:
        best = max(
            confident,
            key=lambda r: (
                SEVERITY_RANK.get((r.get("label") or "").lower(), 0),
                float(r.get("confidence") or 0.0),
            ),
        )
        distinct_labels = sorted({(r.get("label") or "").lower() for r in confident if r.get("label")})
        return {
            "kerusakan_ai": best.get("label"),
            "ai_confidence": best.get("confidence"),
            "tidak_yakin": False,
            "tidak_konsisten": len(distinct_labels) > 1,
            "labels_found": distinct_labels,
        }

    # Semua foto berada di bawah ambang batas keyakinan
    best_uncertain = max(
        valid,
        key=lambda r: (
            float(r.get("confidence") or 0.0),
            SEVERITY_RANK.get((r.get("label") or "").lower(), 0),
        ),
    )
    return {
        "kerusakan_ai": best_uncertain.get("label"),
        "ai_confidence": best_uncertain.get("confidence"),
        "tidak_yakin": True,
        "tidak_konsisten": False,
        "labels_found": [],
    }
