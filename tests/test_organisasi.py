"""Pengujian peran Organisasi, privasi agregat, rencana bantuan, dan deteksi tumpang tindih."""
import io
import sqlite3

import pytest
from PIL import Image

from tangguh import bantuan_rules, config, db


@pytest.fixture
def org_client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "org_test.sqlite3")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "up_org")
    from app import create_app
    app = create_app()
    app.config["TESTING"] = True
    app.config["STRICT_AUTH"] = True
    return app.test_client()


def _login(client, username, password):
    return client.post("/login", data={"username": username, "password": password})


def _logout(client):
    return client.get("/logout")


def _img(color=(80, 90, 100), name="foto.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buf, "JPEG")
    buf.seek(0)
    return (buf, name)


def _seed_citizen_report(
    rid="TG-001",
    nama="Warga Rahasia",
    nik="1302131409500001",
    kec="Kuranji",
    desa="Korong Gadang",
    koordinat="-0.95123 S 100.38456 E",
    skor=8,
    kebutuhan=None,
):
    return db.insert_report(
        {
            "id": rid,
            "nama": nama,
            "nik": nik,
            "no_kk": "1302130111100001",
            "provinsi": "Sumatera Barat",
            "kabupaten": "Kota Padang",
            "kecamatan": kec,
            "desa": desa,
            "koordinat": koordinat,
            "deskripsi": "Rumah rusak berat",
            "foto": "rahasia.jpg",
            "kerusakan_ai": "berat",
            "skor_urgensi": skor,
            "kebutuhan_mendesak": kebutuhan or ["makanan", "air_bersih"],
            "status_bantuan": "belum",
            "status": "terverifikasi",
        },
        [],
        "lolos",
    )


# ──────────────────────────────────────────────────────────────────────────────
# 1. Kelola Organisasi oleh Admin & Akun Nonaktif Tidak Bisa Login
# ──────────────────────────────────────────────────────────────────────────────
def test_admin_kelola_organisasi_dan_nonaktif_ditolak(org_client):
    _login(org_client, "admin", "admin123")
    assert org_client.get("/admin/organisasi").status_code == 200

    # Buat organisasi baru
    res = org_client.post(
        "/admin/organisasi/buat",
        data={
            "username": "pmi_test",
            "password": "sandiorg123",
            "nama_lembaga": "PMI Test Fiktif",
            "org_type": "lembaga_ngo",
            "org_contact": "081200001111",
        },
    )
    assert res.status_code == 302
    orgs = db.list_organizations()
    assert len(orgs) == 1
    org_id = orgs[0]["id"]
    assert orgs[0]["nama_lengkap"] == "PMI Test Fiktif"

    # Login sebagai organisasi berhasil
    _logout(org_client)
    r_login = _login(org_client, "pmi_test", "sandiorg123")
    assert r_login.status_code == 302
    assert "/bantuan" in r_login.location

    # Admin menonaktifkan akun organisasi
    _logout(org_client)
    _login(org_client, "admin", "admin123")
    assert org_client.post(f"/admin/organisasi/{org_id}/toggle").status_code == 302

    # Akun nonaktif tidak bisa login
    _logout(org_client)
    r_fail = _login(org_client, "pmi_test", "sandiorg123")
    assert r_fail.status_code == 401

    # Admin mengaktifkan kembali + reset kata sandi
    _login(org_client, "admin", "admin123")
    org_client.post(f"/admin/organisasi/{org_id}/toggle")
    org_client.post(f"/admin/organisasi/{org_id}/reset-sandi", data={"new_password": "barupass99"})
    _logout(org_client)
    assert _login(org_client, "pmi_test", "barupass99").status_code == 302


# ──────────────────────────────────────────────────────────────────────────────
# 2. Hak Akses Ketat & Privasi Halaman Organisasi
# ──────────────────────────────────────────────────────────────────────────────
def test_hak_akses_dan_privasi_organisasi(org_client):
    org1_id = db.create_organization_user("org_satu", "pass1234", "Lembaga Satu Fiktif", "lembaga_ngo")
    # Buat laporan milik warga/petugas (bukan milik org_satu)
    _seed_citizen_report(
        rid="TG-001",
        nama="Budi Rahasia Warga",
        nik="1302131409507777",
        koordinat="-0.99111 S 100.41222 E",
    )
    # Buat draft milik petugas (bukan milik org_satu)
    db.insert_report({"id": "TG-002", "nama": "Draft Orang Lain", "status": "draft"}, [], "belum_diperiksa")
    # Buat catatan bantuan pada TG-001
    aid_id = db.insert_aid_record({
        "report_id": "TG-001",
        "jenis_bantuan": "makanan",
        "sumber": "pemerintah",
        "status_verifikasi": "menunggu_verifikasi",
    })

    _login(org_client, "org_satu", "pass1234")

    # Organisasi TIDAK BOLEH mengakses endpoint admin, petugas, verifikasi, atau laporan orang lain
    for forbidden_get in (
        "/admin/dashboard",
        "/admin/pemantauan-bantuan",
        "/admin/organisasi",
        "/petugas/dashboard",
        "/verifikasi",
        "/laporan/TG-001",
        "/laporan/baru?draft=TG-002",
        "/foto/rahasia.jpg",
    ):
        assert org_client.get(forbidden_get).status_code == 403, f"Harusnya 403 untuk {forbidden_get}"

    assert org_client.post("/admin/bantuan/{}/verifikasi".format(aid_id), data={"status_verifikasi": "diterima"}).status_code == 403
    assert org_client.post("/laporan/TG-001/verifikasi", data={"status": "terverifikasi", "kerusakan_final": "berat"}).status_code == 403
    assert org_client.post("/draft/TG-002/hapus").status_code == 403

    # Privasi: Halaman /bantuan TIDAK BOLEH memuat NIK, nama penerima, atau koordinat
    resp_bantuan = org_client.get("/bantuan")
    assert resp_bantuan.status_code == 200
    html = resp_bantuan.get_data(as_text=True)
    assert "Korong Gadang" in html
    assert "Budi Rahasia Warga" not in html
    assert "1302131409507777" not in html
    assert "1302****7777" not in html
    assert "-0.99111" not in html

    # Ringkasan AI boleh dibuka organisasi, tetapi hanya angka agregat (tanpa nama/NIK/koordinat)
    for method in ("get", "post"):
        r_sum = getattr(org_client, method)("/ringkasan")
        assert r_sum.status_code == 200
        sh = r_sum.get_data(as_text=True)
        assert "Budi Rahasia Warga" not in sh and "1302131409507777" not in sh and "-0.99111" not in sh

    # Organisasi BOLEH input laporan dan melihat laporan miliknya sendiri
    r_post = org_client.post(
        "/laporan/baru",
        data={
            "nama": "Laporan Lembaga Satu",
            "nik": "1302131409501234",
            "provinsi": "Sumatera Barat",
            "kabupaten": "Kota Padang",
            "kecamatan": "Pauh",
            "desa": "Binuang",
            "deskripsi": "Rumah rusak",
            "setuju": "on",
            "foto": _img(),
        },
        content_type="multipart/form-data",
    )
    assert r_post.status_code == 302
    own_rid = r_post.location.rstrip("/").split("/")[-1].split("?")[0]
    assert org_client.get(f"/laporan/{own_rid}").status_code == 200
    own_list_html = org_client.get("/organisasi/laporan").get_data(as_text=True)
    assert own_rid in own_list_html
    assert "TG-001" not in own_list_html


# ──────────────────────────────────────────────────────────────────────────────
# 3. Rencana Bantuan, Kepemilikan, & Aturan Tumpang Tindih <= 7 Hari
# ──────────────────────────────────────────────────────────────────────────────
def test_rencana_bantuan_dan_peringatan_tumpang_tindih(org_client):
    db.create_organization_user("org_a", "pass1234", "NGO Alpha Fiktif", "lembaga_ngo")
    db.create_organization_user("org_b", "pass1234", "Relawan Beta Fiktif", "relawan")
    _seed_citizen_report(rid="TG-001", kec="Kuranji", desa="Korong Gadang", skor=9)
    _seed_citizen_report(rid="TG-002", kec="Pauh", desa="Limau Manis", skor=8, nik="1302131409500002")

    # Org A buat rencana makanan di Korong Gadang tanggal 2026-12-10
    _login(org_client, "org_a", "pass1234")
    r_a = org_client.post(
        "/bantuan/rencana",
        data={
            "wilayah_level": "nagari",
            "wilayah_nama": "Korong Gadang",
            "kecamatan": "Kuranji",
            "jenis": "makanan",
            "perkiraan_jumlah": "100",
            "satuan": "paket",
            "tanggal_rencana": "2026-12-10",
            "catatan": "Drop balai desa",
        },
        follow_redirects=True,
    )
    assert r_a.status_code == 200
    assert "Potensi Tumpang Tindih" not in r_a.get_data(as_text=True)
    plan_a_id = db.list_aid_plans()[0]["id"]

    # Org B tidak boleh mengubah status rencana milik Org A
    _logout(org_client)
    _login(org_client, "org_b", "pass1234")
    assert org_client.post(f"/bantuan/rencana/{plan_a_id}/status", data={"status": "dibatalkan"}).status_code == 403

    # Org B membuat rencana wilayah + jenis SAMA dalam <= 7 hari (selisih 2 hari) -> PERINGATAN muncul, tetap tersimpan
    r_b_overlap = org_client.post(
        "/bantuan/rencana",
        data={
            "wilayah_level": "nagari",
            "wilayah_nama": "Korong Gadang",
            "kecamatan": "Kuranji",
            "jenis": "makanan",
            "perkiraan_jumlah": "50",
            "satuan": "paket",
            "tanggal_rencana": "2026-12-12",
        },
        follow_redirects=True,
    )
    html_ov = r_b_overlap.get_data(as_text=True)
    assert "Potensi Tumpang Tindih" in html_ov
    assert "NGO Alpha Fiktif" in html_ov
    assert "Limau Manis" in html_ov  # Saran wilayah lain yang masih perlu dibantu
    assert len(db.list_aid_plans()) == 2  # Tetap tersimpan, tidak diblokir

    # Kasus yang TIDAK boleh memunculkan peringatan tumpang tindih:
    all_plans = db.list_aid_plans()
    org_b = db.get_user_by_username("org_b")
    org_a = db.get_user_by_username("org_a")
    # 1) Jenis berbeda
    assert bantuan_rules.detect_plan_overlap(
        {"org_id": org_b["id"], "wilayah_nama": "Korong Gadang", "kecamatan": "Kuranji", "jenis": "kesehatan", "tanggal_rencana": "2026-12-12"},
        all_plans,
    ) is None
    # 2) Wilayah berbeda
    assert bantuan_rules.detect_plan_overlap(
        {"org_id": org_b["id"], "wilayah_nama": "Limau Manis", "kecamatan": "Pauh", "jenis": "makanan", "tanggal_rencana": "2026-12-12"},
        all_plans,
    ) is None
    # 3) Lembaga yang sama (hanya membandingkan rencana milik org_a sendiri)
    only_org_a = [p for p in all_plans if p["org_id"] == org_a["id"]]
    assert bantuan_rules.detect_plan_overlap(
        {"org_id": org_a["id"], "wilayah_nama": "Korong Gadang", "kecamatan": "Kuranji", "jenis": "makanan", "tanggal_rencana": "2026-12-11"},
        only_org_a,
    ) is None
    # 4) Selisih > 7 hari
    assert bantuan_rules.detect_plan_overlap(
        {"org_id": org_b["id"], "wilayah_nama": "Korong Gadang", "kecamatan": "Kuranji", "jenis": "makanan", "tanggal_rencana": "2026-12-25"},
        all_plans,
    ) is None


# ──────────────────────────────────────────────────────────────────────────────
# 4. Bantuan Terkonfirmasi & Realisasi Organisasi -> Admin Terima
# ──────────────────────────────────────────────────────────────────────────────
def test_hanya_status_diterima_dihitung_terkonfirmasi_di_halaman_organisasi(org_client):
    org_id = db.create_organization_user("org_rel", "pass1234", "Relawan Peduli Fiktif", "relawan")
    _seed_citizen_report(rid="TG-001", kec="Kuranji", desa="Korong Gadang", skor=8)

    _login(org_client, "org_rel", "pass1234")
    org_client.post(
        "/bantuan/rencana",
        data={
            "wilayah_level": "nagari",
            "wilayah_nama": "Korong Gadang",
            "kecamatan": "Kuranji",
            "jenis": "makanan",
            "perkiraan_jumlah": "30",
            "satuan": "paket",
            "tanggal_rencana": "2026-12-10",
        },
    )
    plan_id = db.list_aid_plans(org_id=org_id)[0]["id"]

    # Organisasi melaporkan realisasi -> status awal menunggu_verifikasi -> wilayah masih "Perlu dibantu"
    r_real = org_client.post(
        f"/bantuan/rencana/{plan_id}/realisasi",
        data={
            "report_id": "TG-001",
            "jenis_bantuan": "makanan",
            "jumlah": "30 paket",
            "tanggal_diterima": "2026-12-10",
            "keterangan": "Diserahkan di posko",
        },
    )
    assert r_real.status_code == 302
    aids = db.list_aid_records(report_id="TG-001")
    assert len(aids) == 1
    assert aids[0]["status_verifikasi"] == "menunggu_verifikasi"
    assert aids[0]["asal_peran"] == "organisasi"

    html_before = org_client.get("/bantuan").get_data(as_text=True)
    assert '<span class="chip red">Perlu dibantu</span>' in html_before
    assert '<span class="chip blue">Sudah terpenuhi</span>' not in html_before

    # Admin memverifikasi 'diterima' -> angka wilayah & status berubah menjadi "Sudah terpenuhi"
    _logout(org_client)
    _login(org_client, "admin", "admin123")
    org_client.post(f"/admin/bantuan/{aids[0]['id']}/verifikasi", data={"status_verifikasi": "diterima"})

    _logout(org_client)
    _login(org_client, "org_rel", "pass1234")
    html_after = org_client.get("/bantuan").get_data(as_text=True)
    assert '<span class="chip blue">Sudah terpenuhi</span>' in html_after
    assert db.get_aid_summary()["lokasi_kebutuhan_mendesak_belum_terpenuhi"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# 5. Migrasi Non-Destruktif Database Lama
# ──────────────────────────────────────────────────────────────────────────────
def test_migrasi_non_destruktif_tabel_organisasi_dan_aid_plans(tmp_path, monkeypatch):
    old_db = tmp_path / "legacy_org.sqlite3"
    monkeypatch.setattr(config, "DB_PATH", old_db)
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "up_legacy")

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
    con.execute(
        """INSERT INTO reports (id, created_at, nama, nik, kecamatan, nagari, status)
           VALUES ('TG-001', '2026-01-01T10:00:00', 'Data Lama Utuh', '1302131409500001', 'Kubung', 'Selayo', 'terverifikasi')"""
    )
    con.commit()
    con.close()

    db.init_db()
    db.init_db()
    r = db.get_report("TG-001")
    assert r is not None and r["nama"] == "Data Lama Utuh" and r["status"] == "terverifikasi"
    assert db.list_aid_plans() == []
    assert db.list_organizations() == []


# ──────────────────────────────────────────────────────────────────────────────
# Filter wilayah terintegrasi, tab admin, urutan menu, ringkasan AI
# ──────────────────────────────────────────────────────────────────────────────
def _seed_two_wilayah():
    _seed_citizen_report(rid="TG-101", nama="Warga A", nik="1302131409501111", koordinat="-0.9 S 100.4 E")
    db.insert_report({"id": "TG-102", "nama": "Warga B", "nik": "1302131409502222", "status": "terverifikasi",
                      "kecamatan": "Kecamatan Lain", "desa": "Desa Lain", "skor_urgensi": 9,
                      "kebutuhan_mendesak": ["hunian"], "kerusakan_final": "berat"}, [], "belum_diperiksa")


def test_filter_wilayah_dan_kartu_konsisten(org_client):
    from tangguh import bantuan_rules as br
    _seed_two_wilayah()
    rows = br.aggregate_wilayah_stats(db.list_reports(), db.list_aid_records(), [])
    allsum = br.ringkas_wilayah(rows)
    assert allsum["total_rumah"] == sum(w["total_rumah"] for w in rows)
    f = br.filter_wilayah(rows, kecamatan="kecamatan lain")
    assert [w["kecamatan"] for w in f] == ["Kecamatan Lain"]
    assert br.ringkas_wilayah(f)["n_wilayah"] == 1
    assert all(w["status_wilayah"] == "perlu_dibantu" for w in br.filter_wilayah(rows, status="perlu_dibantu"))


def test_kartu_org_ikut_filter(org_client):
    db.create_organization_user("org_f", "pass1234", "Lembaga F Fiktif", "lembaga_ngo")
    _seed_two_wilayah()
    _login(org_client, "org_f", "pass1234")
    full = org_client.get("/bantuan").get_data(as_text=True)
    filt = org_client.get("/bantuan?kecamatan=kecamatan+lain").get_data(as_text=True)
    assert "Desa Lain" in filt and "dari 2 wilayah" in filt
    assert "Menampilkan <b>1</b> dari 2" in filt and "Menampilkan <b>2</b> dari 2" in full


def test_menu_draft_di_bawah_input_laporan(org_client):
    db.create_organization_user("org_n", "pass1234", "Lembaga N Fiktif", "lembaga_ngo")
    _login(org_client, "org_n", "pass1234")
    html = org_client.get("/bantuan").get_data(as_text=True)
    assert html.index("Input Laporan") < html.index(">Draft") < html.index("Laporan Saya")
    assert "Ringkasan AI" in html


def test_admin_pemantauan_tab_dan_belum_dibantu(org_client):
    c = org_client
    _seed_two_wilayah()
    _login(c, "admin", "admin123")
    for tab in ("ringkasan", "belum", "wilayah", "rencana", "verifikasi"):
        r = c.get(f"/admin/pemantauan-bantuan?tab={tab}")
        assert r.status_code == 200, tab
    html = c.get("/admin/pemantauan-bantuan?tab=belum").get_data(as_text=True)
    assert "Desa Lain" in html and "/laporan/TG-102" in html
