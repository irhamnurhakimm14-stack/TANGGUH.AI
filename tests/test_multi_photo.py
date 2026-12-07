"""Pengujian komprehensif fitur multi-foto (maksimal 4 foto per laporan)."""
import io
import sqlite3

import pytest
from PIL import Image

from tangguh import config, db, photos
from tangguh.ml import predict


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "multi_photo.sqlite3")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    from app import create_app
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _make_img_bytes(color=(120, 120, 120), size=(40, 40), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


def _img_file(color=(120, 120, 120), name="foto.jpg", fmt="JPEG", size=(40, 40)):
    return (io.BytesIO(_make_img_bytes(color=color, size=size, fmt=fmt)), name)


BASE_FORM = {
    "nama": "Ahmad Rizky",
    "nik": "1302131409500011",
    "no_kk": "1302130111100011",
    "provinsi": "Sumatera Barat",
    "kabupaten": "Kabupaten Solok",
    "kecamatan": "Kubung",
    "desa": "Selayo",
    "dusun": "Sawah Suduik",
    "koordinat": "0.95393 S 100.62134 E",
    "deskripsi": "Dinding retak dan atap bocor",
    "setuju": "on",
}


# ──────────────────────────────────────────────────────────────────────────────
# 1. Unggah 1, 2, 4 foto berhasil; 5 foto & 0 foto ditolak
# ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("n_fotos", [1, 2, 4])
def test_unggah_1_2_4_foto_berhasil(client, monkeypatch, n_fotos):
    monkeypatch.setattr(
        predict,
        "predict_image",
        lambda p: {"status": "ok", "label": "ringan", "confidence": 0.88, "probs": {}, "classes": [], "note": ""},
    )
    files = [_img_file(color=(i * 40 + 10, 80, 100), name=f"foto_{i}.jpg") for i in range(n_fotos)]
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": files},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    rid = resp.location.rstrip("/").split("/")[-1].split("?")[0]
    rep = db.get_report(rid)
    assert rep is not None
    saved = db.list_report_photos(rid)
    assert len(saved) == n_fotos
    assert [p["urutan"] for p in saved] == list(range(1, n_fotos + 1))
    assert rep["foto"] == saved[0]["filename"]
    for p in saved:
        assert (config.UPLOAD_DIR / p["filename"]).is_file()
        assert p["ai_label"] == "ringan"
        assert p["ai_confidence"] == pytest.approx(0.88)

    detail_html = client.get(f"/laporan/{rid}").get_data(as_text=True)
    assert f"{n_fotos} foto" in detail_html


def test_unggah_5_foto_ditolak_tanpa_simpan_sebagian(client):
    files = [_img_file(color=(i * 40 + 5, 90, 120), name=f"f{i}.jpg") for i in range(5)]
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": files},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "Maksimal 4 foto" in resp.get_data(as_text=True)
    assert db.counts()["total"] == 0
    assert list(config.UPLOAD_DIR.glob("*")) == []


def test_unggah_0_foto_kirim_ditolak_server(client):
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "aksi": "kirim"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "minimal 1 foto" in resp.get_data(as_text=True).lower()
    assert db.counts()["total"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# 2. Draft: tambah foto (tidak menimpa), batas 4 foto, hapus 1 foto, hapus draft
# ──────────────────────────────────────────────────────────────────────────────
def test_draft_3_foto_tambah_2_ditolak_tambah_1_berhasil(client, monkeypatch):
    monkeypatch.setattr(
        predict,
        "predict_image",
        lambda p: {"status": "ok", "label": "sedang_berat", "confidence": 0.82, "probs": {}, "classes": [], "note": ""},
    )
    # Simpan draft dengan 3 foto awal
    files_3 = [_img_file(color=(i * 50 + 10, 60, 70), name=f"d{i}.jpg") for i in range(3)]
    r1 = client.post(
        "/laporan/baru",
        data={"aksi": "draft", "nama": "Budi Draft", "foto": files_3},
        content_type="multipart/form-data",
    )
    assert r1.status_code == 302
    rid = "TG-001"
    assert len(db.list_report_photos(rid)) == 3

    # Tambah 2 foto ke draft (total 5) -> harus ditolak tanpa menimpa / menambah
    files_2 = [_img_file(color=(200, i * 50 + 20, 40), name=f"extra{i}.jpg") for i in range(2)]
    r_fail = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "draft_id": rid, "aksi": "draft", "foto": files_2},
        content_type="multipart/form-data",
    )
    assert r_fail.status_code == 400
    assert "Maksimal 4 foto" in r_fail.get_data(as_text=True)
    assert len(db.list_report_photos(rid)) == 3
    assert len(list(config.UPLOAD_DIR.glob("*"))) == 3

    # Tambah 1 foto ke draft dan kirim (total 4) -> berhasil, foto lama tidak tertimpa
    old_names = [p["filename"] for p in db.list_report_photos(rid)]
    file_1 = [_img_file(color=(220, 210, 30), name="ke4.jpg")]
    r_ok = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "draft_id": rid, "aksi": "kirim", "foto": file_1},
        content_type="multipart/form-data",
    )
    assert r_ok.status_code == 302
    assert f"/laporan/{rid}" in r_ok.location
    final_photos = db.list_report_photos(rid)
    assert len(final_photos) == 4
    assert [p["filename"] for p in final_photos[:3]] == old_names
    assert [p["urutan"] for p in final_photos] == [1, 2, 3, 4]


def test_hapus_satu_foto_dari_draft_dan_hapus_draft_bersih(client):
    files_2 = [_img_file(color=(10, 20, 30), name="satu.jpg"), _img_file(color=(200, 150, 40), name="dua.jpg")]
    client.post(
        "/laporan/baru",
        data={"aksi": "draft", "nama": "Dewi", "foto": files_2},
        content_type="multipart/form-data",
    )
    rid = "TG-001"
    photos_before = db.list_report_photos(rid)
    assert len(photos_before) == 2
    first_id = photos_before[0]["id"]
    first_file = config.UPLOAD_DIR / photos_before[0]["filename"]
    second_file = config.UPLOAD_DIR / photos_before[1]["filename"]
    assert first_file.is_file() and second_file.is_file()

    # Hapus foto pertama (utama) dari draft
    resp = client.post(f"/draft/{rid}/foto/{first_id}/hapus")
    assert resp.status_code == 302
    assert f"draft={rid}" in resp.location

    photos_after = db.list_report_photos(rid)
    assert len(photos_after) == 1
    assert photos_after[0]["urutan"] == 1
    assert db.get_report(rid)["foto"] == photos_after[0]["filename"]
    assert not first_file.exists()
    assert second_file.is_file()

    # Hapus seluruh draft -> sisa foto & file fisik ikut terhapus
    resp_del = client.post(f"/draft/{rid}/hapus")
    assert resp_del.status_code == 302
    assert db.list_report_photos(rid) == []
    assert not second_file.exists()


# ──────────────────────────────────────────────────────────────────────────────
# 3. Foto duplikat, non-gambar, format salah, dan batas 5 MB ditolak
# ──────────────────────────────────────────────────────────────────────────────
def test_foto_duplikat_ditolak(client):
    raw = _make_img_bytes(color=(77, 88, 99))
    files = [(io.BytesIO(raw), "a.jpg"), (io.BytesIO(raw), "b.jpg")]
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": files},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "duplikat" in resp.get_data(as_text=True).lower()
    assert db.counts()["total"] == 0
    assert list(config.UPLOAD_DIR.glob("*")) == []


def test_foto_duplikat_terhadap_draft_ditolak(client):
    raw = _make_img_bytes(color=(15, 25, 35))
    client.post(
        "/laporan/baru",
        data={"aksi": "draft", "nama": "Uji", "foto": [(io.BytesIO(raw), "a.jpg")]},
        content_type="multipart/form-data",
    )
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "draft_id": "TG-001", "aksi": "kirim", "foto": [(io.BytesIO(raw), "sama.jpg")]},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "duplikat" in resp.get_data(as_text=True).lower()
    assert len(db.list_report_photos("TG-001")) == 1


def test_file_non_gambar_dan_ukuran_berlebih_ditolak(client, monkeypatch):
    # File teks menyamar sebagai .jpg
    fake = (io.BytesIO(b"ini bukan gambar asli hanya teks"), "palsu.jpg")
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": [fake]},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "bukan gambar" in resp.get_data(as_text=True).lower()
    assert db.counts()["total"] == 0

    # Ekstensi tidak diizinkan (.gif)
    gif_buf = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(gif_buf, "GIF")
    gif_buf.seek(0)
    resp_gif = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": [(gif_buf, "anim.gif")]},
        content_type="multipart/form-data",
    )
    assert resp_gif.status_code == 400
    assert db.counts()["total"] == 0

    # Uji batas ukuran per foto via helper (simulasi > 5 MB)
    monkeypatch.setattr(photos, "MAX_PHOTO_BYTES", 100)
    big_bytes = _make_img_bytes(color=(10, 10, 10), size=(80, 80))
    assert len(big_bytes) > 100
    from werkzeug.datastructures import FileStorage
    fs = FileStorage(stream=io.BytesIO(big_bytes), filename="besar.jpg", content_type="image/jpeg")
    valid, err = photos.validate_photo_uploads([fs], max_bytes=100)
    assert valid == [] and err is not None and "batas maksimal" in err.lower()


# ──────────────────────────────────────────────────────────────────────────────
# 4. Migrasi non-destruktif database lama -> report_photos
# ──────────────────────────────────────────────────────────────────────────────
def test_migrasi_db_lama_ke_report_photos(tmp_path, monkeypatch):
    old_db = tmp_path / "legacy.sqlite3"
    up_dir = tmp_path / "up"
    up_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "DB_PATH", old_db)
    monkeypatch.setattr(config, "UPLOAD_DIR", up_dir)

    # Buat DB skema lama (tanpa report_photos) berisi 2 laporan
    con = sqlite3.connect(old_db)
    con.executescript("""
        CREATE TABLE reports (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            nama TEXT, nik TEXT, no_kk TEXT,
            kecamatan TEXT, nagari TEXT, jorong TEXT,
            koordinat TEXT, deskripsi TEXT, foto TEXT,
            kerusakan_ai TEXT, ai_confidence REAL,
            kerusakan_final TEXT, penanganan TEXT,
            rules_status TEXT, issues_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'menunggu',
            catatan_admin TEXT
        );
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            nama_lengkap TEXT,
            created_at TEXT NOT NULL
        );
    """)
    (up_dir / "lama1.jpg").write_bytes(_make_img_bytes((55, 66, 77)))
    con.execute(
        """INSERT INTO reports (id, created_at, nama, nik, no_kk, kecamatan, nagari, jorong,
           koordinat, deskripsi, foto, kerusakan_ai, ai_confidence, rules_status, status)
           VALUES ('TG-001', '2026-01-01T10:00:00', 'Pak Lama', '1302131409500001', '1302130111100006',
           'Kubung', 'Selayo', 'Sawah Suduik', '0.95 S 100.62 E', 'Retak lama',
           'lama1.jpg', 'sedang_berat', 0.87, 'lolos', 'terverifikasi')"""
    )
    con.execute(
        """INSERT INTO reports (id, created_at, nama, nik, rules_status, status)
           VALUES ('TG-002', '2026-01-02T10:00:00', 'Tanpa Foto', '1302131409500002', 'lolos', 'menunggu')"""
    )
    con.commit()
    con.close()

    # Jalankan migrasi init_db dua kali (harus idempoten dan non-destruktif)
    db.init_db()
    db.init_db()

    r1 = db.get_report("TG-001")
    r2 = db.get_report("TG-002")
    assert r1["nama"] == "Pak Lama"
    assert r1["status"] == "terverifikasi"
    assert r1["foto"] == "lama1.jpg"
    assert r2["nama"] == "Tanpa Foto"

    p1 = db.list_report_photos("TG-001")
    assert len(p1) == 1
    assert p1[0]["filename"] == "lama1.jpg"
    assert p1[0]["urutan"] == 1
    assert p1[0]["ai_label"] == "sedang_berat"
    assert p1[0]["ai_confidence"] == pytest.approx(0.87)
    assert p1[0]["file_hash"] != ""
    assert db.list_report_photos("TG-002") == []


# ──────────────────────────────────────────────────────────────────────────────
# 5. Agregasi AI: kelas terparah, semua ragu = tidak yakin, konflik = FOTO_TIDAK_KONSISTEN
# ──────────────────────────────────────────────────────────────────────────────
def test_agregasi_ai_kelas_terparah_dan_konflik(client, monkeypatch):
    preds = iter([
        {"status": "ok", "label": "ringan", "confidence": 0.92, "probs": {}, "classes": [], "note": ""},
        {"status": "ok", "label": "sedang_berat", "confidence": 0.74, "probs": {}, "classes": [], "note": ""},
    ])
    monkeypatch.setattr(predict, "predict_image", lambda p: next(preds))

    files = [_img_file((20, 20, 20), "r.jpg"), _img_file((200, 200, 200), "b.jpg")]
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": files},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    rid = resp.location.rstrip("/").split("/")[-1].split("?")[0]
    rep = db.get_report(rid)
    assert rep["kerusakan_ai"] == "sedang_berat"
    assert rep["ai_confidence"] == pytest.approx(0.74)
    codes = {i["code"] for i in rep["issues"]}
    assert "FOTO_TIDAK_KONSISTEN" in codes
    assert "AI_TIDAK_YAKIN" not in codes
    assert rep["status"] == "menunggu"  # Peringatan saja, tidak ditolak otomatis


def test_agregasi_ai_semua_ragu_memunculkan_ai_tidak_yakin(client, monkeypatch):
    preds = iter([
        {"status": "tidak_yakin", "label": "ringan", "confidence": 0.51, "probs": {}, "classes": [], "note": ""},
        {"status": "tidak_yakin", "label": "sedang_berat", "confidence": 0.55, "probs": {}, "classes": [], "note": ""},
    ])
    monkeypatch.setattr(predict, "predict_image", lambda p: next(preds))

    files = [_img_file((30, 40, 50), "u1.jpg"), _img_file((150, 160, 170), "u2.jpg")]
    resp = client.post(
        "/laporan/baru",
        data={**BASE_FORM, "foto": files},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    rid = resp.location.rstrip("/").split("/")[-1].split("?")[0]
    rep = db.get_report(rid)
    codes = {i["code"] for i in rep["issues"]}
    assert "AI_TIDAK_YAKIN" in codes
    assert "FOTO_TIDAK_KONSISTEN" not in codes
    assert rep["ai_confidence"] < 0.60


def test_agregasi_ai_abaikan_foto_ragu_jika_ada_foto_yakin():
    res = photos.aggregate_ai_results([
        {"status": "tidak_yakin", "label": "berat", "confidence": 0.45},
        {"status": "ok", "label": "ringan", "confidence": 0.85},
    ])
    assert res["kerusakan_ai"] == "ringan"
    assert res["ai_confidence"] == pytest.approx(0.85)
    assert res["tidak_yakin"] is False
    assert res["tidak_konsisten"] is False
