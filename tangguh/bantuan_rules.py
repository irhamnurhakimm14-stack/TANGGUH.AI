"""Mesin Aturan Bantuan & Urgensi Pascabencana TANGGUH.AI (Pure Python Rule Engine).

Prinsip:
1. Modul terpisah murni, tidak bergantung pada template UI.
2. Setiap aturan mengembalikan struktur terstandarisasi:
   {"kode": str, "tingkat": str, "pesan": str, "bukti": dict}
3. Kunci rumah tangga bertingkat:
   - NIK sama atau No. KK sama -> 'indikasi_kuat'
   - Nama mirip (>= 0.85) dan wilayah sama -> 'kemungkinan'
   - Selain itu tidak ditandai.
4. Tumpang tindih bantuan:
   - Rumah tangga sama + jenis bantuan sama + sumber berbeda + tanggal <= 7 hari.
   - Diberi label 'Potensi Tumpang Tindih – Perlu Verifikasi'.
5. Hanya status bantuan 'diterima' yang dihitung terkonfirmasi dalam pemenuhan kebutuhan dan ringkasan.
6. Skor urgensi 0-10 dengan faktor transparan.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any, Iterable

# Konstanta batas toleransi tumpang tindih dalam hari
DEFAULT_MAX_OVERLAP_DAYS = 7
DEFAULT_NAME_SIMILARITY_THRESHOLD = 0.85

# Pemetaan resmi jenis bantuan ke kebutuhan mendesak
AID_TO_NEED_MAP = {
    "pangan": "makanan",
    "sembako": "makanan",
    "makanan": "makanan",
    "beras": "makanan",
    "air": "air bersih",
    "air_bersih": "air bersih",
    "sanitasi": "air bersih",
    "hunian": "hunian",
    "tenda": "hunian",
    "terpal": "hunian",
    "shelter": "hunian",
    "kesehatan": "kesehatan",
    "obat": "kesehatan",
    "medis": "kesehatan",
    "pakaian": "pakaian",
    "selimut": "pakaian",
    "sarung": "pakaian",
}

# Label tampilan resmi
LABEL_KEBUTUHAN = {
    "makanan": "Makanan / Pangan",
    "air_bersih": "Air Bersih & Sanitasi",
    "kesehatan": "Pelayanan Medis / Obat-obatan",
    "hunian": "Tempat Tinggal / Tenda / Hunian Darurat",
    "pakaian": "Pakaian & Selimut",
}

LABEL_KELOMPOK_RENTAN = {
    "balita": "Balita / Anak-anak",
    "lansia": "Lanjut Usia (Lansia)",
    "ibu_hamil": "Ibu Hamil / Menyusui",
    "disabilitas": "Penyandang Disabilitas",
    "terluka": "Korban Terluka / Sakit Parah",
}

LABEL_STATUS_BANTUAN = {
    "belum": "Belum Menerima Bantuan",
    "sebagian": "Menerima Sebagian Bantuan",
    "terpenuhi": "Kebutuhan Bantuan Sudah Terpenuhi",
}

LABEL_STATUS_VERIFIKASI_BANTUAN = {
    "menunggu_verifikasi": "Menunggu Verifikasi",
    "diterima": "Diterima (Terkonfirmasi)",
    "ditolak": "Ditolak",
}

# Kamus label rapi untuk sumber/lembaga dan jenis bantuan
SUMBER = {
    "pemerintah": "Pemerintah / BPBD",
    "lembaga_ngo": "Lembaga / NGO",
    "ngo": "Lembaga / NGO",
    "swasta": "Swasta / CSR",
    "relawan": "Komunitas / Relawan",
    "perorangan": "Perorangan / Donatur",
    "pemerintah_lain": "Pemerintah Daerah Lain",
    "tidak_diketahui": "Tidak Diketahui",
}

ORG_TYPES = (
    "lembaga_ngo",
    "swasta",
    "relawan",
    "perorangan",
    "pemerintah_lain",
)

JENIS = {
    "makanan": "Makanan / Pangan",
    "air_bersih": "Air Bersih & Sanitasi",
    "hunian": "Hunian / Tenda / Terpal",
    "kesehatan": "Kesehatan & Obat-obatan",
    "pakaian": "Pakaian & Selimut",
    "lainnya": "Bantuan Lainnya",
}

STATUS_RENCANA = {
    "direncanakan": "Direncanakan",
    "dilaksanakan": "Sedang Dilaksanakan",
    "selesai": "Selesai",
    "dibatalkan": "Dibatalkan",
}


def label_sumber(val: Any) -> str:
    """Ubah kode sumber/tipe organisasi mentah menjadi label tampilan yang rapi."""
    if not val:
        return "-"
    s = str(val).strip()
    low = s.lower()
    if low in SUMBER:
        return SUMBER[low]
    if ":" in s:
        prefix, rest = s.split(":", 1)
        p_low = prefix.strip().lower().replace(" ", "_")
        # Cocokkan variasi seperti "ngo", "lembaga_ngo", "tidak_diketahui"
        if p_low in SUMBER:
            p_lbl = SUMBER[p_low]
            r_clean = rest.strip()
            return f"{p_lbl}: {r_clean}" if r_clean else p_lbl
    return s


def label_jenis(val: Any) -> str:
    """Ubah kode jenis bantuan mentah menjadi label tampilan yang rapi."""
    if not val:
        return "-"
    s = str(val).strip()
    low = s.lower().replace(" ", "_")
    if low in JENIS:
        return JENIS[low]
    # Cek via mapping kategori kanonik bila cocok persis dengan kata kunci
    if low in AID_TO_NEED_MAP:
        canon = AID_TO_NEED_MAP[low].replace(" ", "_")
        if canon in JENIS:
            return JENIS[canon]
    return s


def rule_result(kode: str, tingkat: str, pesan: str, bukti: dict[str, Any]) -> dict[str, Any]:
    """Format standar hasil eksekusi aturan."""
    return {
        "kode": str(kode),
        "tingkat": str(tingkat),  # 'info', 'warning', 'danger'
        "pesan": str(pesan),
        "bukti": dict(bukti),
    }


def clean_digits(val: Any) -> str:
    """Membersihkan NIK / KK dari karakter non-angka."""
    if not val:
        return ""
    s = re.sub(r"\D", "", str(val).strip())
    return s


def norm_name(val: Any) -> str:
    """Normalisasi string nama untuk pencocokan fuzzy."""
    if not val:
        return ""
    s = str(val).lower().strip()
    # Bersihkan gelar umum dan spasi ganda
    s = re.sub(r"\b(bpk|ibu|pak|sdr|sdri|haji|h\.|hj\.)\b", " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def name_similarity(name1: str, name2: str) -> float:
    """Menghitung derajat kemiripan dua nama (0.0 - 1.0).
    Mendukung SequenceMatcher karakter dan Token Containment antarkata."""
    n1 = norm_name(name1)
    n2 = norm_name(name2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    ratio = SequenceMatcher(None, n1, n2).ratio()
    tokens1 = set(n1.split())
    tokens2 = set(n2.split())
    if tokens1 and tokens2:
        # Jika salah satu nama memuat seluruh kata dasar nama lainnya (subset match)
        if tokens1.issubset(tokens2) or tokens2.issubset(tokens1):
            token_ratio = min(len(tokens1), len(tokens2)) / max(len(tokens1), len(tokens2))
            return max(ratio, 0.7 + 0.3 * token_ratio)
    return ratio


def map_aid_to_need(jenis_bantuan: str) -> str:
    """Memetakan jenis bantuan ke kategori kebutuhan standar."""
    if not jenis_bantuan:
        return "lainnya"
    key = str(jenis_bantuan).lower().strip().replace(" ", "_")
    return AID_TO_NEED_MAP.get(key, key)


# -------------------------------------------------------------------------
# 1. Kunci Rumah Tangga Bertingkat
# -------------------------------------------------------------------------

def match_household(rep1: dict, rep2: dict, similarity_threshold: float = DEFAULT_NAME_SIMILARITY_THRESHOLD) -> dict:
    """Mendeteksi apakah dua laporan merujuk pada rumah tangga yang sama.

    Kriteria bertingkat:
    - NIK sama ATAU No. KK sama -> 'indikasi_kuat'
    - Nama mirip (>= similarity_threshold) DAN wilayah sama (Desa/Nagari sama atau Dusun/Jorong sama) -> 'kemungkinan'
    - Selain itu -> cocok = False
    """
    id1 = rep1.get("id") or "L1"
    id2 = rep2.get("id") or "L2"
    if id1 == id2:
        return {"cocok": False, "tingkat_keyakinan": None, "alasan": "Laporan yang sama", "kunci": None}

    nik1 = clean_digits(rep1.get("nik"))
    nik2 = clean_digits(rep2.get("nik"))
    kk1 = clean_digits(rep1.get("no_kk"))
    kk2 = clean_digits(rep2.get("no_kk"))

    # Tingkat 1: NIK sama
    if nik1 and nik2 and len(nik1) >= 12 and len(nik2) >= 12 and nik1 == nik2:
        return {
            "cocok": True,
            "tingkat_keyakinan": "indikasi_kuat",
            "alasan": f"NIK sama ({nik1[-4:]})",
            "kunci": {"jenis": "nik", "nilai_sensor": f"****{nik1[-4:]}"},
        }

    # Tingkat 1: KK sama
    if kk1 and kk2 and len(kk1) >= 12 and len(kk2) >= 12 and kk1 == kk2:
        return {
            "cocok": True,
            "tingkat_keyakinan": "indikasi_kuat",
            "alasan": f"Nomor KK sama ({kk1[-4:]})",
            "kunci": {"jenis": "no_kk", "nilai_sensor": f"****{kk1[-4:]}"},
        }

    # Tingkat 2: Nama mirip + wilayah sama
    nama1 = rep1.get("nama") or ""
    nama2 = rep2.get("nama") or ""
    sim = name_similarity(nama1, nama2)

    if sim >= similarity_threshold:
        desa1 = (rep1.get("desa") or rep1.get("nagari") or "").strip().lower()
        desa2 = (rep2.get("desa") or rep2.get("nagari") or "").strip().lower()
        dusun1 = (rep1.get("dusun") or rep1.get("jorong") or "").strip().lower()
        dusun2 = (rep2.get("dusun") or rep2.get("jorong") or "").strip().lower()
        kec1 = (rep1.get("kecamatan") or "").strip().lower()
        kec2 = (rep2.get("kecamatan") or "").strip().lower()

        wilayah_sama = False
        alasan_wilayah = ""
        if dusun1 and dusun2 and dusun1 == dusun2:
            wilayah_sama = True
            alasan_wilayah = f"dusun/jorong {dusun1}"
        elif desa1 and desa2 and desa1 == desa2:
            wilayah_sama = True
            alasan_wilayah = f"desa/nagari {desa1}"
        elif kec1 and kec2 and kec1 == kec2 and sim >= 0.92:
            wilayah_sama = True
            alasan_wilayah = f"kecamatan {kec1} (nama sangat mirip)"

        if wilayah_sama:
            return {
                "cocok": True,
                "tingkat_keyakinan": "kemungkinan",
                "alasan": f"Nama mirip ({round(sim * 100)}%) pada {alasan_wilayah}",
                "kunci": {"jenis": "nama_wilayah", "kemiripan": round(sim, 2), "wilayah": alasan_wilayah},
            }

    return {"cocok": False, "tingkat_keyakinan": None, "alasan": "Identitas berbeda", "kunci": None}


# -------------------------------------------------------------------------
# 2. Mesin Deteksi Potensi Tumpang Tindih Bantuan (Aid Overlap)
# -------------------------------------------------------------------------

def parse_date(date_str: Any) -> date | None:
    """Parsing tanggal aman dari format YYYY-MM-DD atau ISO string."""
    if not date_str:
        return None
    s = str(date_str).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        return None


def days_difference(d1: Any, d2: Any) -> int | None:
    """Menghitung selisih hari absolut antara dua tanggal."""
    dt1 = parse_date(d1)
    dt2 = parse_date(d2)
    if dt1 and dt2:
        return abs((dt1 - dt2).days)
    return None


def detect_aid_overlap(
    aid_record1: dict,
    rep1: dict,
    aid_record2: dict,
    rep2: dict,
    max_days: int = DEFAULT_MAX_OVERLAP_DAYS,
) -> dict[str, Any] | None:
    """Mengevaluasi apakah sepasang catatan bantuan memiliki indikasi tumpang tindih.

    Kriteria:
    1. Rumah tangga sama ('indikasi_kuat' atau 'kemungkinan').
    2. Jenis bantuan sama (atau memetakan ke kebutuhan yang sama).
    3. Sumber bantuan berbeda (donor berbeda).
    4. Tanggal pemberian dalam rentang waktu <= max_days.

    Hasil: rule_result jika tumpang tindih, None jika tidak.
    """
    # 1. Cek rumah tangga
    hh = match_household(rep1, rep2)
    if not hh["cocok"]:
        return None

    # 2. Cek kesetaraan jenis bantuan
    jenis1 = map_aid_to_need(aid_record1.get("jenis_bantuan", ""))
    jenis2 = map_aid_to_need(aid_record2.get("jenis_bantuan", ""))
    if not jenis1 or not jenis2 or jenis1 != jenis2:
        return None

    # 3. Cek sumber bantuan berbeda
    sumber1 = (aid_record1.get("sumber") or "").strip().lower()
    sumber2 = (aid_record2.get("sumber") or "").strip().lower()
    # Jika sumber sama persis dan laporan sama persis, itu satu penyaluran yang sama
    if sumber1 and sumber2 and sumber1 == sumber2 and aid_record1.get("id") == aid_record2.get("id"):
        return None

    # 4. Cek rentang tanggal
    tgl1 = aid_record1.get("tanggal_diterima") or rep1.get("created_at")
    tgl2 = aid_record2.get("tanggal_diterima") or rep2.get("created_at")
    diff = days_difference(tgl1, tgl2)

    # Bila tanggal tersedia dan melebihi ambang batas, bukan tumpang tindih
    if diff is not None and diff > max_days:
        return None

    bukti = {
        "laporan_1": rep1.get("id"),
        "laporan_2": rep2.get("id"),
        "nama_1": rep1.get("nama"),
        "nama_2": rep2.get("nama"),
        "aid_id_1": aid_record1.get("id"),
        "aid_id_2": aid_record2.get("id"),
        "jenis_bantuan_1": aid_record1.get("jenis_bantuan"),
        "jenis_bantuan_2": aid_record2.get("jenis_bantuan"),
        "kategori_kebutuhan": jenis1,
        "sumber_1": aid_record1.get("sumber") or "Belum dicatat",
        "sumber_2": aid_record2.get("sumber") or "Belum dicatat",
        "tanggal_1": str(tgl1)[:10] if tgl1 else "Tidak ada tanggal",
        "tanggal_2": str(tgl2)[:10] if tgl2 else "Tidak ada tanggal",
        "selisih_hari": diff if diff is not None else 0,
        "tingkat_keyakinan": hh["tingkat_keyakinan"],
        "alasan_rumah_tangga": hh["alasan"],
    }

    pesan = (
        f"Potensi Tumpang Tindih – Perlu Verifikasi: Bantuan '{jenis1.capitalize()}' dari {bukti['sumber_1']} "
        f"dan {bukti['sumber_2']} diterima dalam selisih {bukti['selisih_hari']} hari untuk rumah tangga yang sama "
        f"({hh['alasan']})."
    )

    return rule_result(
        kode="POTENSI_TUMPANG_TINDIH",
        tingkat="warning",
        pesan=pesan,
        bukti=bukti,
    )


# -------------------------------------------------------------------------
# 3. Mesin Penilai Skor Urgensi Bencana (0 - 10)
# -------------------------------------------------------------------------

def calculate_urgency_score(report: dict, aid_records: list[dict] | None = None) -> dict[str, Any]:
    """Menghitung skor urgensi penanganan lokasi bencana skala 0–10.

    Faktor Pembentuk:
    1. Kerusakan Bangunan (0–3 poin)
       - Berat / Hanyut: 3 poin
       - Sedang: 2 poin
       - Ringan: 1 poin
    2. Kebutuhan Mendesak Belum Terpenuhi (0–3 poin)
       - 1 poin per kebutuhan mendesak yang belum terpenuhi (maksimal 3)
    3. Kelompok Rentan (0–2 poin)
       - Ada anggota terluka / sakit parah: 2 poin
       - Ada balita / lansia / ibu hamil / disabilitas: 1 poin (2 poin jika >= 2 jenis)
    4. Status Intervensi Bantuan (0–2 poin)
       - Belum menerima bantuan sama sekali ('belum'): 2 poin
       - Menerima sebagian ('sebagian'): 1 poin
       - Terpenuhi ('terpenuhi'): 0 poin

    Total = clamp(poin, 0, 10)
    """
    faktor = []

    # 1. Kerusakan
    status_kerusakan = (report.get("kerusakan_final") or report.get("kerusakan_ai") or "").strip().lower()
    if status_kerusakan in ("berat", "hanyut"):
        poin_kerusakan = 3
        ket_kerusakan = f"Kerusakan fisik kategori {status_kerusakan.upper()} (prioritas keselamatan darurat)"
    elif status_kerusakan in ("sedang", "sedang_berat"):
        poin_kerusakan = 2
        ket_kerusakan = "Kerusakan fisik sedang / berisiko struktur melemah"
    elif status_kerusakan == "ringan":
        poin_kerusakan = 1
        ket_kerusakan = "Kerusakan fisik ringan, struktur utama masih berdiri"
    else:
        poin_kerusakan = 0
        ket_kerusakan = "Tingkat kerusakan belum terklasifikasi"

    faktor.append({
        "faktor": "Kerusakan Bangunan",
        "poin": poin_kerusakan,
        "max_poin": 3,
        "keterangan": ket_kerusakan,
    })

    # 2. Kebutuhan Mendesak Belum Terpenuhi
    kebutuhan_mendesak = report.get("kebutuhan_mendesak") or []
    if isinstance(kebutuhan_mendesak, str):
        try:
            import json
            kebutuhan_mendesak = json.loads(kebutuhan_mendesak)
        except Exception:
            kebutuhan_mendesak = [k.strip() for k in kebutuhan_mendesak.split(",") if k.strip()]

    # Evaluasi kebutuhan yang sudah dipenuhi oleh bantuan yang statusnya 'diterima'
    confirmed_aid_needs = set()
    if aid_records:
        for a in aid_records:
            if a.get("status_verifikasi") == "diterima":
                need_code = map_aid_to_need(a.get("jenis_bantuan", ""))
                confirmed_aid_needs.add(need_code)

    unmet_needs = [k for k in kebutuhan_mendesak if map_aid_to_need(k) not in confirmed_aid_needs]
    poin_kebutuhan = min(3, len(unmet_needs))
    ket_kebutuhan = (
        f"{len(unmet_needs)} kebutuhan mendesak belum terpenuhi: {', '.join(unmet_needs) if unmet_needs else 'tidak ada'}"
    )
    faktor.append({
        "faktor": "Kebutuhan Mendesak Belum Terpenuhi",
        "poin": poin_kebutuhan,
        "max_poin": 3,
        "keterangan": ket_kebutuhan,
    })

    # 3. Kelompok Rentan
    kelompok_rentan = report.get("kelompok_rentan") or []
    if isinstance(kelompok_rentan, str):
        try:
            import json
            kelompok_rentan = json.loads(kelompok_rentan)
        except Exception:
            kelompok_rentan = [k.strip() for k in kelompok_rentan.split(",") if k.strip()]

    has_terluka = any("terluka" in str(k).lower() for k in kelompok_rentan)
    count_rentan = len(kelompok_rentan)

    if has_terluka:
        poin_rentan = 2
        ket_rentan = "Terdapat anggota keluarga yang terluka / butuh penanganan medis segera"
    elif count_rentan >= 2:
        poin_rentan = 2
        ket_rentan = f"Terdapat {count_rentan} kelompok rentan ({', '.join(kelompok_rentan)})"
    elif count_rentan == 1:
        poin_rentan = 1
        ket_rentan = f"Terdapat kelompok rentan: {kelompok_rentan[0]}"
    else:
        poin_rentan = 0
        ket_rentan = "Tidak ada laporan kelompok rentan"

    faktor.append({
        "faktor": "Kelompok Rentan",
        "poin": poin_rentan,
        "max_poin": 2,
        "keterangan": ket_rentan,
    })

    # 4. Status Bantuan
    status_bantuan = (report.get("status_bantuan") or "belum").strip().lower()
    if status_bantuan == "belum":
        poin_bantuan = 2
        ket_bantuan = "Lokasi belum menerima bantuan apa pun sejak kejadian"
    elif status_bantuan == "sebagian":
        poin_bantuan = 1
        ket_bantuan = "Lokasi baru menerima sebagian bantuan, kebutuhan lain masih mendesak"
    elif status_bantuan in ("terpenuhi", "cukup"):
        poin_bantuan = 0
        ket_bantuan = "Seluruh kebutuhan pokok utama dilaporkan telah terpenuhi"
    else:
        poin_bantuan = 1
        ket_bantuan = f"Status bantuan: {status_bantuan}"

    faktor.append({
        "faktor": "Status Intervensi Bantuan",
        "poin": poin_bantuan,
        "max_poin": 2,
        "keterangan": ket_bantuan,
    })

    total_skor = min(10, max(0, poin_kerusakan + poin_kebutuhan + poin_rentan + poin_bantuan))

    if total_skor >= 9:
        kategori_urgensi = "Kritis"
        tingkat_warna = "danger"
    elif total_skor >= 7:
        kategori_urgensi = "Tinggi"
        tingkat_warna = "danger"
    elif total_skor >= 4:
        kategori_urgensi = "Sedang"
        tingkat_warna = "warning"
    else:
        kategori_urgensi = "Rendah"
        tingkat_warna = "info"

    return {
        "skor": total_skor,
        "kategori": kategori_urgensi,
        "tingkat": tingkat_warna,
        "faktor": faktor,
        "unmet_needs": unmet_needs,
        "confirmed_aid_needs": list(confirmed_aid_needs),
    }


# -------------------------------------------------------------------------
# 4. Pemeriksaan Komprehensif Berbasis Aturan (Full Evaluation)
# -------------------------------------------------------------------------

def validate_aid_consistency(
    status_bantuan: str,
    kebutuhan_mendesak: list[str],
    aid_records: list[dict],
) -> list[dict[str, Any]]:
    """Memeriksa konsistensi logis pengisian data bantuan dan kebutuhan saat pengiriman laporan.
    PENTING: Seluruh temuan bersifat PERINGATAN (warning), bukan penolakan otomatis."""
    findings = []
    st = (status_bantuan or "belum").strip().lower()
    has_aids = bool(aid_records and len(aid_records) > 0)
    has_needs = bool(kebutuhan_mendesak and len(kebutuhan_mendesak) > 0)

    # 1. Status 'belum' tapi ada rincian bantuan
    if st == "belum" and has_aids:
        findings.append(rule_result(
            kode="STATUS_BELUM_TETAPI_ADA_BANTUAN",
            tingkat="warning",
            pesan="Status bantuan dicatat 'Belum menerima bantuan', namun terdapat rincian bantuan yang dicatat. Mohon periksa kembali.",
            bukti={"status_bantuan": st, "jumlah_bantuan_tercatat": len(aid_records)},
        ))

    # 2. Status 'cukup' tapi masih mencentang kebutuhan mendesak
    if st in ("cukup", "terpenuhi") and has_needs:
        findings.append(rule_result(
            kode="STATUS_CUKUP_TETAPI_ADA_KEBUTUHAN",
            tingkat="warning",
            pesan="Status bantuan dicatat 'Cukup / Terpenuhi', namun masih ada kebutuhan mendesak yang dicentang. Mohon periksa kembali.",
            bukti={"status_bantuan": st, "kebutuhan_mendesak": kebutuhan_mendesak},
        ))

    # 3. Status 'sebagian' atau 'cukup' tanpa rincian bantuan
    if st in ("sebagian", "cukup", "terpenuhi") and not has_aids:
        findings.append(rule_result(
            kode="STATUS_DIBANTU_TANPA_RINCIAN",
            tingkat="warning",
            pesan="Status bantuan dicatat 'Menerima sebagian / Cukup', namun belum ada rincian catatan bantuan yang dilampirkan.",
            bukti={"status_bantuan": st, "jumlah_bantuan_tercatat": 0},
        ))

    return findings


def evaluate_aid_and_urgency(
    report: dict,
    report_aid_records: list[dict],
    all_reports: list[dict],
    all_aid_records: list[dict],
    max_days: int = DEFAULT_MAX_OVERLAP_DAYS,
) -> list[dict[str, Any]]:
    """Mengevaluasi seluruh aturan bantuan dan urgensi pada satu laporan.

    Mengembalikan daftar rule_result:
    [
        {"kode": ..., "tingkat": ..., "pesan": ..., "bukti": ...},
        ...
    ]
    """
    results: list[dict[str, Any]] = []
    rid = report.get("id")

    # Aturan 1: Lokasi Belum Menerima Bantuan
    st_bantuan = (report.get("status_bantuan") or "belum").strip().lower()
    if st_bantuan == "belum":
        results.append(rule_result(
            kode="BELUM_DIBANTU",
            tingkat="warning",
            pesan="Lokasi belum menerima bantuan.",
            bukti={"laporan_id": rid, "status_bantuan": "belum"},
        ))

    # Aturan 2: Kebutuhan Spesifik Belum Terpenuhi
    urgency = calculate_urgency_score(report, report_aid_records)
    for unmet in urgency.get("unmet_needs", []):
        label = LABEL_KEBUTUHAN.get(unmet, unmet.capitalize())
        tingkat_need = "danger" if unmet in ("makanan", "air_bersih") else "warning"
        results.append(rule_result(
            kode=f"KEBUTUHAN_{unmet.upper()}_BELUM_TERPENUHI",
            tingkat=tingkat_need,
            pesan=f"Kebutuhan {label} belum terpenuhi.",
            bukti={"laporan_id": rid, "kebutuhan": unmet, "label": label},
        ))

    # Aturan 3: Kerusakan Berat dan Kelompok Rentan Terluka
    kerusakan = (report.get("kerusakan_final") or report.get("kerusakan_ai") or "").strip().lower()
    kelompok_rentan = report.get("kelompok_rentan") or []
    if isinstance(kelompok_rentan, str):
        try:
            import json
            kelompok_rentan = json.loads(kelompok_rentan)
        except Exception:
            kelompok_rentan = [k.strip() for k in kelompok_rentan.split(",") if k.strip()]

    has_terluka = any("terluka" in str(k).lower() for k in kelompok_rentan)
    if kerusakan in ("berat", "hanyut") and has_terluka:
        results.append(rule_result(
            kode="KERUSAKAN_BERAT_DAN_TERLUKA",
            tingkat="danger",
            pesan="Kerusakan berat dan terdapat anggota keluarga yang terluka.",
            bukti={"laporan_id": rid, "kerusakan": kerusakan, "kelompok_rentan": kelompok_rentan},
        ))

    # Aturan 4: Skor Urgensi Tinggi / Kritis
    if urgency["skor"] >= 7:
        results.append(rule_result(
            kode="URGENSI_TINGGI",
            tingkat="danger",
            pesan=f"Prioritas penanganan darurat: Skor Urgensi {urgency['skor']}/10 ({urgency['kategori']}).",
            bukti={"laporan_id": rid, "skor": urgency["skor"], "kategori": urgency["kategori"], "faktor": urgency["faktor"]},
        ))

    # Aturan 5: Deteksi Potensi Tumpang Tindih Bantuan terhadap seluruh catatan bantuan lain
    reports_map = {r.get("id"): r for r in all_reports if r.get("id")}
    for aid_target in report_aid_records:
        for other_aid in all_aid_records:
            other_rid = other_aid.get("report_id")
            if not other_rid:
                continue
            # Bandingkan jika beda catatan bantuan (baik beda laporan maupun catatan beda dalam satu laporan)
            if other_aid.get("id") == aid_target.get("id"):
                continue

            other_rep = reports_map.get(other_rid)
            if not other_rep:
                continue

            overlap = detect_aid_overlap(aid_target, report, other_aid, other_rep, max_days=max_days)
            if overlap:
                # Hindari duplikasi hasil yang persis sama
                pair_key = tuple(sorted([str(aid_target.get("id")), str(other_aid.get("id"))]))
                overlap["bukti"]["pair_key"] = pair_key
                if not any(r.get("bukti", {}).get("pair_key") == pair_key for r in results):
                    results.append(overlap)

    return results


# ---------------------------------------------------------------------------
# Definisi Terpadu Mendesak, Agregasi Wilayah, dan Deteksi Tumpang Tindih Rencana
# ---------------------------------------------------------------------------

def is_mendesak_belum_terpenuhi(report: dict, report_aids: list[dict] | None = None) -> bool:
    """Definisi tunggal: mendesak = skor urgensi >= 5 DAN belum ada bantuan berstatus 'diterima'."""
    skor = int(report.get("skor_urgensi") or 0)
    has_confirmed = any((a.get("status_verifikasi") or "").lower() == "diterima" for a in (report_aids or []))
    return skor >= 5 and not has_confirmed


def _norm_wilayah(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower())


def aggregate_wilayah_stats(
    all_reports: list[dict],
    all_aids: list[dict],
    all_plans: list[dict] | None = None,
) -> list[dict[str, Any]]:
    """Menghitung statistik agregat per wilayah (desa/nagari + kecamatan) tanpa data pribadi."""
    aids_by_rep: dict[str, list[dict]] = {}
    for a in all_aids:
        aids_by_rep.setdefault(a.get("report_id", ""), []).append(a)

    # Kelompokkan rencana aktif ('direncanakan', 'dilaksanakan') per wilayah
    plans_by_wilayah: dict[str, list[dict]] = {}
    for p in (all_plans or []):
        if (p.get("status") or "").lower() not in ("direncanakan", "dilaksanakan"):
            continue
        w_name = _norm_wilayah(p.get("wilayah_nama"))
        kec_name = _norm_wilayah(p.get("kecamatan"))
        plans_by_wilayah.setdefault(f"{w_name}|{kec_name}", []).append(p)
        plans_by_wilayah.setdefault(w_name, []).append(p)

    per_wilayah: dict[str, dict[str, Any]] = {}
    for r in all_reports:
        desa = (r.get("desa") or r.get("nagari") or "Wilayah Lain").strip()
        kec = (r.get("kecamatan") or "-").strip()
        wkey = f"{desa} ({kec})"
        if wkey not in per_wilayah:
            per_wilayah[wkey] = {
                "desa": desa,
                "kecamatan": kec,
                "total_rumah": 0,
                "total_skor_urgensi": 0,
                "belum_ada_bantuan_terkonfirmasi": 0,
                "terkonfirmasi_count": 0,
                "mendesak_belum_dibantu": 0,
                "kebutuhan_counter": {},
            }
        pw = per_wilayah[wkey]
        pw["total_rumah"] += 1
        pw["total_skor_urgensi"] += int(r.get("skor_urgensi") or 0)

        rep_aids = aids_by_rep.get(r.get("id", ""), [])
        has_confirmed = any((a.get("status_verifikasi") or "").lower() == "diterima" for a in rep_aids)
        if has_confirmed:
            pw["terkonfirmasi_count"] += 1
        else:
            pw["belum_ada_bantuan_terkonfirmasi"] += 1

        if is_mendesak_belum_terpenuhi(r, rep_aids):
            pw["mendesak_belum_dibantu"] += 1

        raw_needs = r.get("kebutuhan_mendesak") or []
        if isinstance(raw_needs, str):
            raw_needs = [x.strip() for x in raw_needs.split(",") if x.strip()]
        for need in raw_needs:
            key_n = str(need).strip().lower().replace(" ", "_")
            if key_n:
                pw["kebutuhan_counter"][key_n] = pw["kebutuhan_counter"].get(key_n, 0) + 1

    wilayah_list: list[dict[str, Any]] = []
    for wkey, pw in per_wilayah.items():
        avg_score = round(pw["total_skor_urgensi"] / max(1, pw["total_rumah"]), 1)
        top_needs = sorted(pw["kebutuhan_counter"].items(), key=lambda x: x[1], reverse=True)
        top_needs_str = ", ".join(f"{label_jenis(k)} ({v})" for k, v in top_needs[:3]) or "-"

        if avg_score >= 8:
            kategori_urgensi, badge_class = "Kritis", "red"
        elif avg_score >= 6:
            kategori_urgensi, badge_class = "Tinggi", "amber"
        elif avg_score >= 4:
            kategori_urgensi, badge_class = "Sedang", "amber"
        else:
            kategori_urgensi, badge_class = "Rendah", "blue"

        if pw["terkonfirmasi_count"] == 0:
            status_wilayah = "perlu_dibantu"
            status_wilayah_label = "Perlu dibantu"
            status_wilayah_badge = "red"
        elif pw["belum_ada_bantuan_terkonfirmasi"] > 0:
            status_wilayah = "sebagian"
            status_wilayah_label = "Sebagian"
            status_wilayah_badge = "amber"
        else:
            status_wilayah = "sudah_terpenuhi"
            status_wilayah_label = "Sudah terpenuhi"
            status_wilayah_badge = "blue"

        w_norm = _norm_wilayah(pw["desa"])
        k_norm = _norm_wilayah(pw["kecamatan"])
        matched_plans = plans_by_wilayah.get(f"{w_norm}|{k_norm}") or []
        if not matched_plans and k_norm in ("", "-"):
            matched_plans = plans_by_wilayah.get(w_norm, [])

        wilayah_list.append({
            "wilayah": wkey,
            "desa": pw["desa"],
            "kecamatan": pw["kecamatan"],
            "total_rumah": pw["total_rumah"],
            "belum_ada_bantuan_terkonfirmasi": pw["belum_ada_bantuan_terkonfirmasi"],
            "terkonfirmasi_count": pw["terkonfirmasi_count"],
            "mendesak_belum_dibantu": pw["mendesak_belum_dibantu"],
            "avg_skor": avg_score,
            "kategori_urgensi": kategori_urgensi,
            "badge_class": badge_class,
            "status_wilayah": status_wilayah,
            "status_wilayah_label": status_wilayah_label,
            "status_wilayah_badge": status_wilayah_badge,
            "top_needs": top_needs_str,
            "need_keys": list(pw["kebutuhan_counter"].keys()),
            "active_plans": matched_plans,
        })

    # Urutan default: paling mendesak & belum dibantu di atas
    wilayah_list.sort(
        key=lambda x: (-x["mendesak_belum_dibantu"], -x["belum_ada_bantuan_terkonfirmasi"], -x["avg_skor"])
    )
    return wilayah_list


def filter_wilayah(wilayah_list: list[dict[str, Any]], jenis: str = "", kecamatan: str = "", status: str = "") -> list[dict[str, Any]]:
    """Filter tunggal untuk halaman admin & organisasi (jenis kebutuhan, kecamatan, status wilayah)."""
    jenis = (jenis or "").strip().lower()
    kecamatan = (kecamatan or "").strip().lower()
    status = (status or "").strip().lower()
    out = []
    for w in wilayah_list:
        if kecamatan and (w.get("kecamatan") or "").strip().lower() != kecamatan:
            continue
        if status and w.get("status_wilayah") != status:
            continue
        if jenis:
            needs = {map_aid_to_need(k) for k in w.get("need_keys", [])}
            if map_aid_to_need(jenis) not in needs:
                continue
        out.append(w)
    return out


def ringkas_wilayah(wilayah_list: list[dict[str, Any]]) -> dict[str, int]:
    """Angka kartu ringkasan yang DIHITUNG dari daftar wilayah, jadi selalu sama dengan tabel & ikut filter."""
    return {
        "n_wilayah": len(wilayah_list),
        "total_rumah": sum(w["total_rumah"] for w in wilayah_list),
        "belum_dibantu_rumah": sum(w["belum_ada_bantuan_terkonfirmasi"] for w in wilayah_list),
        "mendesak": sum(w["mendesak_belum_dibantu"] for w in wilayah_list),
        "n_perlu_dibantu": sum(1 for w in wilayah_list if w["status_wilayah"] == "perlu_dibantu"),
        "n_sebagian": sum(1 for w in wilayah_list if w["status_wilayah"] == "sebagian"),
        "n_terpenuhi": sum(1 for w in wilayah_list if w["status_wilayah"] == "sudah_terpenuhi"),
    }


def detect_plan_overlap(
    new_plan: dict[str, Any],
    existing_plans: list[dict[str, Any]],
    wilayah_stats: list[dict[str, Any]] | None = None,
    max_days: int = DEFAULT_MAX_OVERLAP_DAYS,
) -> dict[str, Any] | None:
    """Aturan murni deteksi potensi tumpang tindih rencana bantuan antar lembaga.

    Jika wilayah + jenis yang sama sudah memiliki rencana lembaga LAIN dengan status
    'direncanakan' atau 'dilaksanakan' dalam rentang <= 7 hari dari tanggal_rencana,
    kembalikan {kode, tingkat, pesan, bukti} dengan saran wilayah lain yang masih 'Perlu dibantu'.
    Peringatan ini TIDAK memblokir organisasi untuk melanjutkan rencana.
    """
    new_org = new_plan.get("org_id")
    new_wil = _norm_wilayah(new_plan.get("wilayah_nama"))
    new_kec = _norm_wilayah(new_plan.get("kecamatan"))
    new_cat = map_aid_to_need(new_plan.get("jenis") or "")
    new_date = parse_date(new_plan.get("tanggal_rencana"))

    if not new_wil or not new_cat or new_date is None:
        return None

    konflik: list[dict[str, Any]] = []
    for p in existing_plans:
        if new_plan.get("id") and p.get("id") == new_plan.get("id"):
            continue
        if (p.get("status") or "").lower() not in ("direncanakan", "dilaksanakan"):
            continue
        if new_org is not None and p.get("org_id") == new_org:
            continue
        other_wil = _norm_wilayah(p.get("wilayah_nama"))
        if other_wil != new_wil:
            continue
        other_kec = _norm_wilayah(p.get("kecamatan"))
        if new_kec and other_kec and new_kec != "-" and other_kec != "-" and other_kec != new_kec:
            continue
        other_cat = map_aid_to_need(p.get("jenis") or "")
        if other_cat != new_cat:
            continue
        other_date = parse_date(p.get("tanggal_rencana"))
        if other_date is None:
            continue
        diff_days = abs((new_date - other_date).days)
        if diff_days <= max_days:
            konflik.append({
                "plan_id": p.get("id"),
                "lembaga": p.get("org_nama") or f"Organisasi #{p.get('org_id')}",
                "jenis": label_jenis(p.get("jenis")),
                "tanggal_rencana": p.get("tanggal_rencana"),
                "status": p.get("status"),
                "selisih_hari": diff_days,
            })

    if not konflik:
        return None

    # Cari saran wilayah lain yang masih 'Perlu dibantu'
    saran_wilayah: list[str] = []
    for w in (wilayah_stats or []):
        if w.get("status_wilayah") == "perlu_dibantu" and _norm_wilayah(w.get("desa")) != new_wil:
            saran_wilayah.append(f"{w['desa']} ({w['kecamatan']})")
        if len(saran_wilayah) >= 3:
            break

    first = konflik[0]
    saran_txt = (
        f" Pertimbangkan wilayah lain yang masih perlu dibantu: {', '.join(saran_wilayah)}."
        if saran_wilayah
        else ""
    )
    pesan = (
        f"Potensi Tumpang Tindih – Perlu Koordinasi: {first['lembaga']} sudah merencanakan "
        f"{first['jenis']} di {new_plan.get('wilayah_nama')} pada {first['tanggal_rencana']} "
        f"(selisih {first['selisih_hari']} hari).{saran_txt}"
    )

    return rule_result(
        kode="OVERLAP_RENCANA_BANTUAN",
        tingkat="warning",
        pesan=pesan,
        bukti={
            "wilayah": new_plan.get("wilayah_nama"),
            "kecamatan": new_plan.get("kecamatan"),
            "jenis": label_jenis(new_plan.get("jenis")),
            "tanggal_rencana": new_plan.get("tanggal_rencana"),
            "selisih_hari": first["selisih_hari"],
            "konflik": konflik,
            "saran_wilayah": saran_wilayah,
        },
    )
