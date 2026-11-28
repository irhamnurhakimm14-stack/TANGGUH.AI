"""Seed demo data untuk Pemantauan Bantuan & Urgensi Pascabencana.

Membuat 12 laporan fiktif yang mencakup berbagai skenario:
- Pasangan tumpang tindih bantuan (sama KK, sama kategori, beda donor, beda < 7 hari)
- Lokasi belum menerima bantuan sama sekali
- Lokasi dengan kerusakan parah + kelompok rentan
- Lokasi dengan bantuan sebagian

PERINGATAN: Semua data adalah DATA DEMO FIKTIF, bukan data warga nyata.
Jalankan dengan: python scripts/seed_demo_bantuan.py

Aman dijalankan berulang kali (melewati duplikasi NIK yang sudah ada).
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Tambahkan root project ke sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from tangguh import config, db  # noqa: E402

# ──────────────────────────────────────────────────────────────────────────────
# Data laporan fiktif
# ──────────────────────────────────────────────────────────────────────────────
TODAY = datetime.now().date().isoformat()
YESTERDAY = (datetime.now() - timedelta(days=1)).date().isoformat()
WEEK_AGO = (datetime.now() - timedelta(days=7)).date().isoformat()
TWO_WEEKS = (datetime.now() - timedelta(days=14)).date().isoformat()

LAPORAN = [
    # ── SKENARIO 1: Pasangan tumpang tindih bantuan ──────────────────────────
    # Rumah tangga yang sama menerima bantuan makanan dari 2 sumber berbeda
    # dalam selang < 7 hari → harus terdeteksi sebagai potensi tumpang tindih
    {
        "nama": "[DEMO] Rudi Santoso Fiktif",
        "nik": "1375011501900001",
        "no_kk": "1375010000000011",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Kuranji",
        "desa": "Korong Gadang",
        "dusun": "Blok A",
        "rt_rw": "03/01",
        "koordinat": "-0.9500 S 100.3800 E",
        "deskripsi": "[DATA DEMO FIKTIF] Atap jebol, dinding retak parah.",
        "kerusakan_bangunan": "berat",
        "status_bantuan": "sebagian",
        "kebutuhan_mendesak": "makanan,air_bersih",
        "kelompok_rentan": "balita,lansia",
        "deskripsi_kebutuhan": "[DEMO] Butuh bantuan segera",
        "skor_urgensi": 8,
        "faktor_urgensi": '[{"label":"Kerusakan Berat","poin":4},{"label":"Kelompok Rentan","poin":2}]',
        "status": "terverifikasi",
        "aids": [
            {"sumber": "pemerintah", "nama_pemberi": "BPBD Kota Padang", "jenis": "makanan",
             "tanggal": YESTERDAY, "jumlah": "50 kg beras", "status_verifikasi": "diterima"},
            {"sumber": "lembaga_ngo", "nama_pemberi": "PMI Kota Padang", "jenis": "makanan",
             "tanggal": TODAY, "jumlah": "2 dus mie instan", "status_verifikasi": "menunggu_verifikasi"},
        ],
    },
    # ── SKENARIO 2: Lokasi parah tanpa bantuan ───────────────────────────────
    {
        "nama": "[DEMO] Sari Dewi Fiktif",
        "nik": "1375011501900002",
        "no_kk": "1375010000000022",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Kuranji",
        "desa": "Korong Gadang",
        "dusun": "Blok B",
        "rt_rw": "04/01",
        "koordinat": "-0.9510 S 100.3800 E",
        "deskripsi": "[DATA DEMO FIKTIF] Rumah hanyut terbawa banjir.",
        "kerusakan_bangunan": "hanyut",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": "makanan,air_bersih,hunian,kesehatan",
        "kelompok_rentan": "ibu_hamil,balita",
        "deskripsi_kebutuhan": "[DEMO] Sangat membutuhkan tempat tinggal sementara",
        "skor_urgensi": 10,
        "faktor_urgensi": '[{"label":"Kerusakan Hanyut","poin":5},{"label":"Belum Ada Bantuan","poin":3}]',
        "status": "terverifikasi",
        "aids": [],
    },
    # ── SKENARIO 3: Sebagian bantuan ─────────────────────────────────────────
    {
        "nama": "[DEMO] Andi Prasetyo Fiktif",
        "nik": "1375011501900003",
        "no_kk": "1375010000000033",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Nanggalo",
        "desa": "Gurun Laweh",
        "dusun": "Komplek A",
        "rt_rw": "01/02",
        "koordinat": "-0.9000 S 100.3700 E",
        "deskripsi": "[DATA DEMO FIKTIF] Dinding retak, lantai terendam.",
        "kerusakan_bangunan": "sedang",
        "status_bantuan": "sebagian",
        "kebutuhan_mendesak": "air_bersih,kesehatan",
        "kelompok_rentan": "penyandang_disabilitas",
        "deskripsi_kebutuhan": "[DEMO] Butuh kursi roda dan obat-obatan",
        "skor_urgensi": 6,
        "faktor_urgensi": '[{"label":"Kerusakan Sedang","poin":2},{"label":"Disabilitas","poin":2}]',
        "status": "terverifikasi",
        "aids": [
            {"sumber": "swasta", "nama_pemberi": "PT. Semen Padang Fiktif", "jenis": "hunian",
             "tanggal": WEEK_AGO, "jumlah": "1 unit huntara", "status_verifikasi": "diterima"},
        ],
    },
    # ── SKENARIO 4: Sudah cukup bantuan ──────────────────────────────────────
    {
        "nama": "[DEMO] Bima Kurniawan Fiktif",
        "nik": "1375011501900004",
        "no_kk": "1375010000000044",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Nanggalo",
        "desa": "Gurun Laweh",
        "dusun": "Komplek B",
        "rt_rw": "02/02",
        "koordinat": "-0.9010 S 100.3700 E",
        "deskripsi": "[DATA DEMO FIKTIF] Atap bocor, sudah diperbaiki sementara.",
        "kerusakan_bangunan": "ringan",
        "status_bantuan": "cukup",
        "kebutuhan_mendesak": "",
        "kelompok_rentan": "",
        "deskripsi_kebutuhan": "[DEMO] Sudah ditangani",
        "skor_urgensi": 1,
        "faktor_urgensi": '[{"label":"Kerusakan Ringan","poin":1}]',
        "status": "terverifikasi",
        "aids": [
            {"sumber": "pemerintah", "nama_pemberi": "Kelurahan Gurun Laweh Fiktif", "jenis": "kesehatan",
             "tanggal": TWO_WEEKS, "jumlah": "Paket P3K", "status_verifikasi": "diterima"},
            {"sumber": "perorangan", "nama_pemberi": "Donatur Anonim", "jenis": "pakaian",
             "tanggal": WEEK_AGO, "jumlah": "2 koper pakaian", "status_verifikasi": "diterima"},
        ],
    },
    # ── SKENARIO 5-8: Wilayah berbeda dengan tingkat urgensi bervariasi ───────
    {
        "nama": "[DEMO] Fitri Handayani Fiktif",
        "nik": "1375011501900005",
        "no_kk": "1375010000000055",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Pauh",
        "desa": "Binuang Kampuang Dalam",
        "dusun": "Jorong I",
        "rt_rw": "01/01",
        "koordinat": "-0.9800 S 100.4100 E",
        "deskripsi": "[DATA DEMO FIKTIF] Tanah longsor menimpa bagian belakang rumah.",
        "kerusakan_bangunan": "berat",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": "makanan,hunian",
        "kelompok_rentan": "lansia",
        "deskripsi_kebutuhan": "[DEMO] Lansia tinggal sendirian, butuh evakuasi",
        "skor_urgensi": 7,
        "faktor_urgensi": '[{"label":"Kerusakan Berat","poin":4},{"label":"Lansia","poin":1}]',
        "status": "terverifikasi",
        "aids": [],
    },
    {
        "nama": "[DEMO] Hendro Wibowo Fiktif",
        "nik": "1375011501900006",
        "no_kk": "1375010000000066",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Pauh",
        "desa": "Binuang Kampuang Dalam",
        "dusun": "Jorong II",
        "rt_rw": "02/01",
        "koordinat": "-0.9810 S 100.4100 E",
        "deskripsi": "[DATA DEMO FIKTIF] Retak pada dinding, belum ada kerusakan struktural.",
        "kerusakan_bangunan": "ringan",
        "status_bantuan": "sebagian",
        "kebutuhan_mendesak": "air_bersih",
        "kelompok_rentan": "",
        "deskripsi_kebutuhan": "[DEMO] Air sumur tercemar lumpur",
        "skor_urgensi": 3,
        "faktor_urgensi": '[{"label":"Kerusakan Ringan","poin":1},{"label":"Air Bersih","poin":1}]',
        "status": "diteruskan",
        "aids": [
            {"sumber": "lembaga_ngo", "nama_pemberi": "ACT Fiktif", "jenis": "air_bersih",
             "tanggal": TODAY, "jumlah": "2 drum air", "status_verifikasi": "menunggu_verifikasi"},
        ],
    },
    {
        "nama": "[DEMO] Lina Mariani Fiktif",
        "nik": "1375011501900007",
        "no_kk": "1375010000000077",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Lubuk Kilangan",
        "desa": "Baringin",
        "dusun": "Padang Besi",
        "rt_rw": "05/03",
        "koordinat": "-0.9950 S 100.4200 E",
        "deskripsi": "[DATA DEMO FIKTIF] Rumah rusak total akibat banjir bandang.",
        "kerusakan_bangunan": "hanyut",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": "makanan,air_bersih,hunian,kesehatan,pakaian",
        "kelompok_rentan": "balita,lansia,ibu_hamil,penyandang_disabilitas",
        "deskripsi_kebutuhan": "[DEMO] Seluruh anggota keluarga mengungsi, butuh semua jenis bantuan",
        "skor_urgensi": 10,
        "faktor_urgensi": '[{"label":"Kerusakan Hanyut","poin":5},{"label":"Multi Rentan","poin":3}]',
        "status": "terverifikasi",
        "aids": [],
    },
    {
        "nama": "[DEMO] Dodi Firmansyah Fiktif",
        "nik": "1375011501900008",
        "no_kk": "1375010000000088",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Lubuk Kilangan",
        "desa": "Baringin",
        "dusun": "Padang Besi",
        "rt_rw": "06/03",
        "koordinat": "-0.9960 S 100.4200 E",
        "deskripsi": "[DATA DEMO FIKTIF] Kolom bangunan retak diagonal.",
        "kerusakan_bangunan": "sedang",
        "status_bantuan": "tidak_tahu",
        "kebutuhan_mendesak": "kesehatan",
        "kelompok_rentan": "anggota_luka",
        "deskripsi_kebutuhan": "[DEMO] Ada anggota keluarga terluka, butuh penanganan medis",
        "skor_urgensi": 5,
        "faktor_urgensi": '[{"label":"Kerusakan Sedang","poin":2},{"label":"Luka-luka","poin":2}]',
        "status": "menunggu",
        "aids": [],
    },
    # ── SKENARIO 9-12: Berbagai kombinasi untuk statistik wilayah ─────────────
    {
        "nama": "[DEMO] Reza Maulana Fiktif",
        "nik": "1375011501900009",
        "no_kk": "1375010000000099",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Lubuk Begalung",
        "desa": "Kampung Baru",
        "dusun": "RW 01",
        "rt_rw": "01/01",
        "koordinat": "-1.0100 S 100.3600 E",
        "deskripsi": "[DATA DEMO FIKTIF] Plafon runtuh, kondisi warga aman.",
        "kerusakan_bangunan": "ringan",
        "status_bantuan": "cukup",
        "kebutuhan_mendesak": "",
        "kelompok_rentan": "",
        "deskripsi_kebutuhan": "",
        "skor_urgensi": 1,
        "faktor_urgensi": '[{"label":"Kerusakan Ringan","poin":1}]',
        "status": "terverifikasi",
        "aids": [
            {"sumber": "perorangan", "nama_pemberi": "Mahasiswa KKN Fiktif", "jenis": "pakaian",
             "tanggal": WEEK_AGO, "jumlah": "10 paket pakaian", "status_verifikasi": "diterima"},
        ],
    },
    {
        "nama": "[DEMO] Wahyu Nugroho Fiktif",
        "nik": "1375011501900010",
        "no_kk": "1375010000000100",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Lubuk Begalung",
        "desa": "Kampung Baru",
        "dusun": "RW 02",
        "rt_rw": "02/01",
        "koordinat": "-1.0110 S 100.3600 E",
        "deskripsi": "[DATA DEMO FIKTIF] Rumah terendam 1 meter, furniture rusak.",
        "kerusakan_bangunan": "sedang",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": "makanan,pakaian",
        "kelompok_rentan": "balita",
        "deskripsi_kebutuhan": "[DEMO] 2 balita butuh susu dan pampers",
        "skor_urgensi": 5,
        "faktor_urgensi": '[{"label":"Kerusakan Sedang","poin":2},{"label":"Balita","poin":1}]',
        "status": "diteruskan",
        "aids": [],
    },
    {
        "nama": "[DEMO] Yuni Astuti Fiktif",
        "nik": "1375011501900011",
        "no_kk": "1375010000000111",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Padang Utara",
        "desa": "Ulak Karang Utara",
        "dusun": "Gang Merpati",
        "rt_rw": "03/02",
        "koordinat": "-0.8800 S 100.3500 E",
        "deskripsi": "[DATA DEMO FIKTIF] Retak ringan pada dinding luar.",
        "kerusakan_bangunan": "ringan",
        "status_bantuan": "sebagian",
        "kebutuhan_mendesak": "makanan",
        "kelompok_rentan": "",
        "deskripsi_kebutuhan": "[DEMO] Stok makanan habis",
        "skor_urgensi": 2,
        "faktor_urgensi": '[{"label":"Kerusakan Ringan","poin":1},{"label":"Makanan","poin":1}]',
        "status": "menunggu",
        "aids": [
            {"sumber": "tidak_diketahui", "nama_pemberi": "Tidak Diketahui", "jenis": "makanan",
             "tanggal": YESTERDAY, "jumlah": "1 paket sembako", "status_verifikasi": "menunggu_verifikasi"},
        ],
    },
    {
        "nama": "[DEMO] Zainul Arifin Fiktif",
        "nik": "1375011501900012",
        "no_kk": "1375010000000122",
        "provinsi": "SUMATERA BARAT",
        "kabupaten": "KOTA PADANG",
        "kecamatan": "Padang Utara",
        "desa": "Ulak Karang Utara",
        "dusun": "Gang Flamingo",
        "rt_rw": "04/02",
        "koordinat": "-0.8810 S 100.3500 E",
        "deskripsi": "[DATA DEMO FIKTIF] Bangunan semi permanen ambruk total.",
        "kerusakan_bangunan": "berat",
        "status_bantuan": "belum",
        "kebutuhan_mendesak": "hunian,makanan",
        "kelompok_rentan": "lansia,penyandang_disabilitas",
        "deskripsi_kebutuhan": "[DEMO] Lansia paraplegic, butuh hunian aksesibel",
        "skor_urgensi": 8,
        "faktor_urgensi": '[{"label":"Kerusakan Berat","poin":4},{"label":"Rentan Tinggi","poin":2}]',
        "status": "terverifikasi",
        "aids": [],
    },
]


def main():
    import json
    conn = db.connect()
    db._migrate(conn)

    created = 0
    skipped = 0
    aid_created = 0

    for lap in LAPORAN:
        # Cek apakah NIK sudah ada
        existing = conn.execute(
            "SELECT id FROM reports WHERE nik = ?", (lap["nik"],)
        ).fetchone()

        if existing:
            rid = existing["id"]
            print(f"  SKIP (sudah ada): {lap['nama']} [{rid}]")
            skipped += 1
        else:
            # Insert laporan
            cur = conn.execute(
                """INSERT INTO reports
                   (nama, nik, no_kk, provinsi, kabupaten, kecamatan, desa, dusun, rt_rw,
                    koordinat, deskripsi, kerusakan_bangunan, status_bantuan,
                    kebutuhan_mendesak, kelompok_rentan, deskripsi_kebutuhan,
                    skor_urgensi, faktor_urgensi, status, petugas_nama,
                    rules_status, rules_issues)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    lap["nama"], lap["nik"], lap["no_kk"],
                    lap.get("provinsi", ""), lap.get("kabupaten", ""),
                    lap.get("kecamatan", ""), lap.get("desa", ""),
                    lap.get("dusun", ""), lap.get("rt_rw", ""),
                    lap.get("koordinat", ""), lap["deskripsi"],
                    lap.get("kerusakan_bangunan", ""), lap.get("status_bantuan", "belum"),
                    lap.get("kebutuhan_mendesak", ""), lap.get("kelompok_rentan", ""),
                    lap.get("deskripsi_kebutuhan", ""),
                    lap.get("skor_urgensi", 0),
                    lap.get("faktor_urgensi", "[]"),
                    lap.get("status", "menunggu"),
                    "Demo Seed Script",
                    "lolos", "[]"
                )
            )
            conn.commit()

            # Get auto-assigned ID
            rid_row = conn.execute(
                "SELECT id FROM reports WHERE nik = ?", (lap["nik"],)
            ).fetchone()
            rid = rid_row["id"]
            created += 1
            print(f"  BUAT: {lap['nama']} [{rid}]")

        # Insert aid records (selalu, bahkan untuk yang sudah ada - jika belum ada)
        for aid in lap.get("aids", []):
            existing_aid = conn.execute(
                "SELECT id FROM aid_records WHERE report_id = ? AND nama_pemberi = ? AND jenis_bantuan = ?",
                (rid, aid["nama_pemberi"], aid["jenis"])
            ).fetchone()
            if not existing_aid:
                conn.execute(
                    """INSERT INTO aid_records
                       (report_id, sumber, nama_pemberi, jenis_bantuan, tanggal_bantuan,
                        jumlah_bantuan, status_verifikasi)
                       VALUES (?,?,?,?,?,?,?)""",
                    (rid, aid["sumber"], aid["nama_pemberi"], aid["jenis"],
                     aid["tanggal"], aid.get("jumlah", ""), aid.get("status_verifikasi", "menunggu_verifikasi"))
                )
                conn.commit()
                aid_created += 1
                print(f"      + Bantuan: {aid['jenis']} dari {aid['nama_pemberi']}")

    conn.close()
    print(f"\n✓ Selesai: {created} laporan baru, {skipped} dilewati, {aid_created} catatan bantuan ditambahkan.")
    print(f"  Buka: http://127.0.0.1:5000/admin/pemantauan-bantuan")


if __name__ == "__main__":
    main()
