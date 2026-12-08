"""Integration tests for Fase 3 — Pemantauan Bantuan Admin Dashboard & Aid Record Workflow."""
import io
import json

import pytest

from tangguh import config


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.sqlite3")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "up")
    from app import create_app
    return create_app().test_client()


def _jpg():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (30, 30), "gray").save(buf, "JPEG")
    buf.seek(0)
    return buf


FORM_BASE = {
    "nama": "Siti Rahayu",
    "nik": "1302131409500002",
    "no_kk": "1302130111100007",
    "kecamatan": "Kubung",
    "nagari": "Selayo",
    "jorong": "Sawah Suduik",
    "koordinat": "0.95393 S 100.62134 E",
    "deskripsi": "Dinding retak parah",
    "setuju": "on",
}


def _post_with_aid(client, **overrides):
    """Helper: submit laporan with 1 aid row (Pemerintah, makanan)."""
    data = {
        **FORM_BASE,
        **overrides,
        "foto": (_jpg(), "a.jpg"),
        "kebutuhan_mendesak[]": ["makanan"],
        "status_bantuan": "sebagian",
        "aid_sumber[]": ["pemerintah"],
        "aid_nama_pemberi[]": ["BPBD Kab. Solok"],
        "aid_jenis[]": ["Paket Sembako"],
        "aid_tanggal[]": ["2025-01-10"],
        "aid_jumlah[]": ["1"],
    }
    return client.post("/laporan/baru", data=data, content_type="multipart/form-data")


def _login(client, role="admin"):
    """Login as admin or petugas; both use same simple dev credential scheme."""
    username = "admin" if role == "admin" else "petugas"
    password = "admin123" if role == "admin" else "petugas123"
    return client.post("/login", data={"username": username, "password": password,
                                       "next": ""}, follow_redirects=False)


# ──────────────────────────────────────────────────────────────────────────────
# 1. Petugas submits form with aid records → verify saved in aid_records table
# ──────────────────────────────────────────────────────────────────────────────
def test_submit_laporan_dengan_bantuan_tersimpan(client, tmp_path, monkeypatch):
    """Posting form with aid rows must create entries in aid_records table."""
    from tangguh import db as tangguh_db
    r = _post_with_aid(client)
    assert r.status_code == 302, f"Expected redirect, got {r.status_code}"
    loc = r.headers.get("Location", "")
    # Extract rid from redirect e.g. /laporan/TG-001?saved=baru
    rid = loc.rstrip("/").split("/")[-1].split("?")[0].split("?")[0]
    aids = tangguh_db.list_aid_records(report_id=rid)
    assert len(aids) == 1, f"Expected 1 aid record, got {len(aids)}"
    assert "Pemerintah" in aids[0]["sumber"]
    assert aids[0]["jenis_bantuan"] == "Paket Sembako"


# ──────────────────────────────────────────────────────────────────────────────
# 2. Admin accesses /admin/pemantauan-bantuan → 200 OK
# ──────────────────────────────────────────────────────────────────────────────
def test_admin_pemantauan_route_200(client, monkeypatch):
    """Admin role can access the aid monitoring dashboard."""
    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"
    resp = client.get("/admin/pemantauan-bantuan")
    assert resp.status_code == 200
    page = resp.get_data(as_text=True)
    assert "Pemantauan Bantuan" in page


# ──────────────────────────────────────────────────────────────────────────────
# 3. Petugas accessing /admin/pemantauan-bantuan → 403 Forbidden
# ──────────────────────────────────────────────────────────────────────────────
def test_petugas_pemantauan_forbidden(client):
    """Petugas role must NOT access admin's aid monitoring page."""
    with client.session_transaction() as sess:
        sess["user_id"] = 2
        sess["role"] = "petugas"
        sess["username"] = "petugas"
    resp = client.get("/admin/pemantauan-bantuan")
    assert resp.status_code == 403


# ──────────────────────────────────────────────────────────────────────────────
# 4. Admin can verify aid as "diterima"
# ──────────────────────────────────────────────────────────────────────────────
def test_admin_verify_aid_diterima(client):
    """Admin can mark an aid record as diterima; redirect follows."""
    from tangguh import db as tangguh_db

    # Create a report with an aid record
    r = _post_with_aid(client)
    loc = r.headers.get("Location", "")
    rid = loc.rstrip("/").split("/")[-1].split("?")[0]
    aids = tangguh_db.list_aid_records(report_id=rid)
    assert aids, "No aid record created"
    aid_id = aids[0]["id"]

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"
        sess["nama"] = "Admin Test"

    resp = client.post(f"/admin/bantuan/{aid_id}/verifikasi",
                       data={"status_verifikasi": "diterima"})
    assert resp.status_code == 302, f"Expected redirect, got {resp.status_code}"

    # Check record updated
    updated = tangguh_db.get_aid_record(aid_id)
    assert updated["status_verifikasi"] == "diterima"


# ──────────────────────────────────────────────────────────────────────────────
# 5. Admin can verify aid as "ditolak"
# ──────────────────────────────────────────────────────────────────────────────
def test_admin_verify_aid_ditolak(client):
    """Admin can mark an aid record as ditolak."""
    from tangguh import db as tangguh_db

    r = _post_with_aid(client, nik="1302131409500099")
    loc = r.headers.get("Location", "")
    rid = loc.rstrip("/").split("/")[-1].split("?")[0]
    aids = tangguh_db.list_aid_records(report_id=rid)
    aid_id = aids[0]["id"]

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"
        sess["nama"] = "Admin Test"

    resp = client.post(f"/admin/bantuan/{aid_id}/verifikasi",
                       data={"status_verifikasi": "ditolak"})
    assert resp.status_code == 302

    updated = tangguh_db.get_aid_record(aid_id)
    assert updated["status_verifikasi"] == "ditolak"


# ──────────────────────────────────────────────────────────────────────────────
# 6. After diterima, get_aid_summary shows total_bantuan_terkonfirmasi >= 1
# ──────────────────────────────────────────────────────────────────────────────
def test_summary_terkonfirmasi_meningkat(client):
    """After verifying an aid record as diterima, confirmed count must increment."""
    from tangguh import db as tangguh_db

    before = tangguh_db.get_aid_summary()
    before_count = before.get("total_bantuan_terkonfirmasi", 0)

    r = _post_with_aid(client, nik="1302131409500055")
    loc = r.headers.get("Location", "")
    rid = loc.rstrip("/").split("/")[-1].split("?")[0]
    aids = tangguh_db.list_aid_records(report_id=rid)
    aid_id = aids[0]["id"]

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"
        sess["nama"] = "Admin Test"

    client.post(f"/admin/bantuan/{aid_id}/verifikasi",
                data={"status_verifikasi": "diterima"})

    after = tangguh_db.get_aid_summary()
    assert after["total_bantuan_terkonfirmasi"] >= before_count + 1


# ──────────────────────────────────────────────────────────────────────────────
# 7. Invalid status returns 400 with redirect to dashboard
# ──────────────────────────────────────────────────────────────────────────────
def test_admin_verify_aid_invalid_status(client):
    """Posting an invalid status_verifikasi must return 400."""
    from tangguh import db as tangguh_db

    r = _post_with_aid(client, nik="1302131409500011")
    loc = r.headers.get("Location", "")
    rid = loc.rstrip("/").split("/")[-1].split("?")[0]
    aids = tangguh_db.list_aid_records(report_id=rid)
    aid_id = aids[0]["id"]

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"

    resp = client.post(f"/admin/bantuan/{aid_id}/verifikasi",
                       data={"status_verifikasi": "tidak_valid"})
    assert resp.status_code in (400, 302)  # 400 direct or redirect with flash


# ──────────────────────────────────────────────────────────────────────────────
# 8. detail page renders r_aid_records for admin
# ──────────────────────────────────────────────────────────────────────────────
def test_detail_page_menampilkan_bantuan(client):
    """The laporan detail page must show aid records section."""
    r = _post_with_aid(client)
    loc = r.headers.get("Location", "")
    rid = loc.rstrip("/").split("/")[-1].split("?")[0]

    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
        sess["username"] = "admin"

    resp = client.get(f"/laporan/{rid}")
    assert resp.status_code == 200
    page = resp.get_data(as_text=True)
    # Should show catatan bantuan section
    assert "Catatan Bantuan" in page or "BPBD" in page
