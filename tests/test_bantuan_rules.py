"""Pengujian Unit Mesin Aturan Bantuan, Deteksi Tumpang Tindih, Skor Urgensi, dan Skema Database (Fase 1)."""
import io
import pytest
from PIL import Image

from tangguh import config, db, bantuan_rules


@pytest.fixture
def clean_db(tmp_path, monkeypatch):
    """Fixture database terisolasi untuk pengujian."""
    test_db = tmp_path / "test_bantuan.sqlite3"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    db.init_db()
    return test_db


# -----------------------------------------------------------------------------
# 1. Pengujian Format Hasil Aturan Terstandarisasi
# -----------------------------------------------------------------------------

def test_rule_result_format():
    res = bantuan_rules.rule_result(
        kode="TEST_KODE",
        tingkat="warning",
        pesan="Pesan uji coba",
        bukti={"id": "TG-001", "detail": "Nilai bukti"}
    )
    assert isinstance(res, dict)
    assert set(res.keys()) == {"kode", "tingkat", "pesan", "bukti"}
    assert res["kode"] == "TEST_KODE"
    assert res["tingkat"] == "warning"
    assert res["pesan"] == "Pesan uji coba"
    assert res["bukti"]["id"] == "TG-001"


# -----------------------------------------------------------------------------
# 2. Pengujian Kunci Rumah Tangga Bertingkat
# -----------------------------------------------------------------------------

def test_match_household_nik_level1():
    rep1 = {"id": "TG-001", "nama": "Ahmad Dani", "nik": "1302131409500001", "no_kk": "1302130111100006", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Ahmad D.", "nik": "1302131409500001", "no_kk": "9999999999999999", "desa": "Koto Baru"}

    res = bantuan_rules.match_household(rep1, rep2)
    assert res["cocok"] is True
    assert res["tingkat_keyakinan"] == "indikasi_kuat"
    assert "NIK" in res["alasan"]
    assert res["kunci"]["jenis"] == "nik"


def test_match_household_kk_level1():
    rep1 = {"id": "TG-001", "nama": "Siti Nurhaliza", "nik": "1302131409500001", "no_kk": "1302130111100006", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Budi Santoso", "nik": "1302131409500002", "no_kk": "1302130111100006", "desa": "Selayo"}

    res = bantuan_rules.match_household(rep1, rep2)
    assert res["cocok"] is True
    assert res["tingkat_keyakinan"] == "indikasi_kuat"
    assert "KK" in res["alasan"]
    assert res["kunci"]["jenis"] == "no_kk"


def test_match_household_name_similarity_level2():
    # Nama mirip (Sutan Bagindo vs Sutan Bagindo Rajo), wilayah sama (desa Selayo)
    rep1 = {"id": "TG-001", "nama": "Sutan Bagindo", "nik": "1302131409500001", "no_kk": "1302130111100006", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Sutan Bagindo Rajo", "nik": "1302131409509999", "no_kk": "1302130111109999", "desa": "Selayo"}

    res = bantuan_rules.match_household(rep1, rep2)
    assert res["cocok"] is True
    assert res["tingkat_keyakinan"] == "kemungkinan"
    assert "Nama mirip" in res["alasan"]


def test_match_household_different_identity_no_mark():
    # Nama beda, NIK beda, KK beda -> tidak ditandai
    rep1 = {"id": "TG-001", "nama": "Budi Santoso", "nik": "1302131409500001", "no_kk": "1302130111100001", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Joko Widodo", "nik": "1302131409500002", "no_kk": "1302130111100002", "desa": "Koto Baru"}

    res = bantuan_rules.match_household(rep1, rep2)
    assert res["cocok"] is False
    assert res["tingkat_keyakinan"] is None


# -----------------------------------------------------------------------------
# 3. Pengujian Deteksi Potensi Tumpang Tindih Bantuan (Overlap)
# -----------------------------------------------------------------------------

def test_detect_aid_overlap_valid():
    rep1 = {"id": "TG-001", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}

    aid1 = {
        "id": 1,
        "report_id": "TG-001",
        "jenis_bantuan": "pangan",
        "sumber": "Pemerintah (Dinsos)",
        "tanggal_diterima": "2026-11-20",
    }
    aid2 = {
        "id": 2,
        "report_id": "TG-002",
        "jenis_bantuan": "sembako",  # sinonim pangan/makanan
        "sumber": "NGO Relawan Peduli",
        "tanggal_diterima": "2026-11-23",  # selisih 3 hari (<= 7 hari)
    }

    res = bantuan_rules.detect_aid_overlap(aid1, rep1, aid2, rep2, max_days=7)
    assert res is not None
    assert res["kode"] == "POTENSI_TUMPANG_TINDIH"
    assert res["tingkat"] == "warning"
    assert "Potensi Tumpang Tindih – Perlu Verifikasi" in res["pesan"]
    assert res["bukti"]["selisih_hari"] == 3
    assert res["bukti"]["kategori_kebutuhan"] == "makanan"
    assert res["bukti"]["tingkat_keyakinan"] == "indikasi_kuat"


def test_detect_aid_overlap_same_donor_not_flagged():
    rep = {"id": "TG-001", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}
    aid = {"id": 1, "report_id": "TG-001", "jenis_bantuan": "pangan", "sumber": "Dinsos", "tanggal_diterima": "2026-11-20"}

    # Sumber sama dan ID sama
    res = bantuan_rules.detect_aid_overlap(aid, rep, aid, rep, max_days=7)
    assert res is None


def test_detect_aid_overlap_different_aid_type_not_flagged():
    rep1 = {"id": "TG-001", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}

    aid1 = {"id": 1, "report_id": "TG-001", "jenis_bantuan": "pangan", "sumber": "Dinsos", "tanggal_diterima": "2026-11-20"}
    aid2 = {"id": 2, "report_id": "TG-002", "jenis_bantuan": "tenda", "sumber": "BNPB", "tanggal_diterima": "2026-11-21"}

    # Beda jenis kebutuhan: pangan vs hunian -> tidak overlap
    res = bantuan_rules.detect_aid_overlap(aid1, rep1, aid2, rep2, max_days=7)
    assert res is None


def test_detect_aid_overlap_exceeds_max_days():
    rep1 = {"id": "TG-001", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}
    rep2 = {"id": "TG-002", "nama": "Pak Sutan", "nik": "1302131409500001", "desa": "Selayo"}

    aid1 = {"id": 1, "report_id": "TG-001", "jenis_bantuan": "pangan", "sumber": "Dinsos", "tanggal_diterima": "2026-11-01"}
    aid2 = {"id": 2, "report_id": "TG-002", "jenis_bantuan": "sembako", "sumber": "NGO", "tanggal_diterima": "2026-11-20"}

    # Selisih 19 hari (> 7 hari) -> bukan overlap, kebutuhan wajar susulan
    res = bantuan_rules.detect_aid_overlap(aid1, rep1, aid2, rep2, max_days=7)
    assert res is None


# -----------------------------------------------------------------------------
# 4. Pengujian Pemetaan Bantuan ke Kebutuhan
# -----------------------------------------------------------------------------

def test_map_aid_to_need():
    assert bantuan_rules.map_aid_to_need("pangan") == "makanan"
    assert bantuan_rules.map_aid_to_need("sembako") == "makanan"
    assert bantuan_rules.map_aid_to_need("beras") == "makanan"
    assert bantuan_rules.map_aid_to_need("air bersih") == "air bersih"
    assert bantuan_rules.map_aid_to_need("tenda") == "hunian"
    assert bantuan_rules.map_aid_to_need("obat") == "kesehatan"
    assert bantuan_rules.map_aid_to_need("selimut") == "pakaian"


# -----------------------------------------------------------------------------
# 5. Pengujian Skor Urgensi Bencana (0 - 10)
# -----------------------------------------------------------------------------

def test_calculate_urgency_score_all_factors():
    report = {
        "id": "TG-001",
        "kerusakan_final": "berat",  # 3 poin
        "kebutuhan_mendesak": ["makanan", "air_bersih", "kesehatan"],  # 3 poin
        "kelompok_rentan": ["balita", "lansia"],  # 2 poin
        "status_bantuan": "belum",  # 2 poin
    }
    # 3 + 3 + 2 + 2 = 10 poin (Kritis)
    urgency = bantuan_rules.calculate_urgency_score(report, aid_records=[])
    assert urgency["skor"] == 10
    assert urgency["kategori"] == "Kritis"
    assert urgency["tingkat"] == "danger"
    assert len(urgency["faktor"]) == 4

    # Periksa faktor rincian
    f_dict = {f["faktor"]: f["poin"] for f in urgency["faktor"]}
    assert f_dict["Kerusakan Bangunan"] == 3
    assert f_dict["Kebutuhan Mendesak Belum Terpenuhi"] == 3
    assert f_dict["Kelompok Rentan"] == 2
    assert f_dict["Status Intervensi Bantuan"] == 2


def test_calculate_urgency_score_injured_person():
    report = {
        "id": "TG-002",
        "kerusakan_ai": "sedang",  # 2 poin
        "kebutuhan_mendesak": ["kesehatan"],  # 1 poin
        "kelompok_rentan": ["anggota keluarga terluka"],  # 2 poin
        "status_bantuan": "sebagian",  # 1 poin
    }
    # 2 + 1 + 2 + 1 = 6 poin (Sedang)
    urgency = bantuan_rules.calculate_urgency_score(report, aid_records=[])
    assert urgency["skor"] == 6
    assert urgency["kategori"] == "Sedang"


def test_calculate_urgency_score_with_confirmed_aid():
    report = {
        "id": "TG-003",
        "kerusakan_final": "ringan",  # 1 poin
        "kebutuhan_mendesak": ["makanan"],  # Awalnya butuh makanan
        "kelompok_rentan": [],  # 0 poin
        "status_bantuan": "terpenuhi",  # 0 poin
    }
    # Bantuan pangan sudah berstatus 'diterima'
    aids = [{"id": 1, "report_id": "TG-003", "jenis_bantuan": "pangan", "status_verifikasi": "diterima"}]

    urgency = bantuan_rules.calculate_urgency_score(report, aid_records=aids)
    # Kebutuhan makanan sudah terpenuhi via bantuan terkonfirmasi
    assert "makanan" not in urgency["unmet_needs"]
    assert urgency["skor"] == 1  # hanya 1 poin dari kerusakan ringan


# -----------------------------------------------------------------------------
# 6. Pengujian Aturan Bantuan Lengkap (Full Evaluation)
# -----------------------------------------------------------------------------

def test_evaluate_aid_and_urgency_full():
    rep1 = {
        "id": "TG-001",
        "nama": "Pak Sutan",
        "nik": "1302131409500001",
        "kerusakan_final": "berat",
        "kelompok_rentan": ["terluka"],
        "kebutuhan_mendesak": ["makanan", "air_bersih"],
        "status_bantuan": "belum",
        "desa": "Selayo",
    }
    rep2 = {
        "id": "TG-002",
        "nama": "Pak Sutan",
        "nik": "1302131409500001",
        "kerusakan_final": "sedang",
        "kelompok_rentan": [],
        "kebutuhan_mendesak": [],
        "status_bantuan": "sebagian",
        "desa": "Selayo",
    }

    aid1 = {"id": 10, "report_id": "TG-001", "jenis_bantuan": "pangan", "sumber": "Dinsos", "tanggal_diterima": "2026-11-25"}
    aid2 = {"id": 11, "report_id": "TG-002", "jenis_bantuan": "pangan", "sumber": "NGO", "tanggal_diterima": "2026-11-26"}

    results = bantuan_rules.evaluate_aid_and_urgency(
        report=rep1,
        report_aid_records=[aid1],
        all_reports=[rep1, rep2],
        all_aid_records=[aid1, aid2],
        max_days=7
    )

    kodes = [r["kode"] for r in results]
    assert "BELUM_DIBANTU" in kodes
    assert "KERUSAKAN_BERAT_DAN_TERLUKA" in kodes
    assert "URGENSI_TINGGI" in kodes
    assert "POTENSI_TUMPANG_TINDIH" in kodes

    # Verifikasi format tiap rule
    for r in results:
        assert "kode" in r and "tingkat" in r and "pesan" in r and "bukti" in r


# -----------------------------------------------------------------------------
# 7. Pengujian Database CRUD & Perhitungan Bantuan (Hanya 'Diterima' Dihitung)
# -----------------------------------------------------------------------------

def test_database_aid_records_crud_and_confirmed_counting(clean_db):
    # Buat laporan
    rec = {
        "id": "TG-101",
        "nama": "Warga Uji",
        "nik": "1302131409500001",
        "provinsi": "Sumatera Barat",
        "kabupaten": "Kabupaten Solok",
        "kecamatan": "Kubung",
        "desa": "Selayo",
        "deskripsi": "Atap roboh",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": ["makanan", "air_bersih"],
    }
    db.insert_report(rec, [], "lolos")

    # Insert 3 catatan bantuan dengan status berbeda
    id1 = db.insert_aid_record({
        "report_id": "TG-101",
        "jenis_bantuan": "pangan",
        "jumlah": "10 kg beras",
        "sumber": "Dinsos",
        "status_verifikasi": "diterima",  # Terverifikasi
    })
    id2 = db.insert_aid_record({
        "report_id": "TG-101",
        "jenis_bantuan": "air",
        "jumlah": "5 galon",
        "sumber": "Relawan A",
        "status_verifikasi": "menunggu_verifikasi",  # Menunggu
    })
    id3 = db.insert_aid_record({
        "report_id": "TG-101",
        "jenis_bantuan": "hunian",
        "jumlah": "1 tenda",
        "sumber": "Lembaga B",
        "status_verifikasi": "ditolak",  # Ditolak
    })

    assert id1 > 0 and id2 > 0 and id3 > 0
    all_aids = db.list_aid_records("TG-101")
    assert len(all_aids) == 3

    # Verifikasi ringkasan: HANYA 'diterima' yang dihitung terkonfirmasi!
    summary = db.get_aid_summary()
    assert summary["total_bantuan_terkonfirmasi"] == 1
    assert summary["total_bantuan_menunggu"] == 1
    assert summary["total_bantuan_ditolak"] == 1

    # Verifikasi fungsi verify_aid_record
    db.verify_aid_record(id2, "diterima", diverifikasi_oleh="admin")
    aid2_updated = db.get_aid_record(id2)
    assert aid2_updated["status_verifikasi"] == "diterima"
    assert aid2_updated["diverifikasi_oleh"] == "admin"

    summary_after = db.get_aid_summary()
    assert summary_after["total_bantuan_terkonfirmasi"] == 2
    assert summary_after["total_bantuan_menunggu"] == 0

    # Hapus satu record
    assert db.delete_aid_record(id3) is True
    assert len(db.list_aid_records("TG-101")) == 2
