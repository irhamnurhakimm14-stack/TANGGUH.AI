"""Seed data demo FIKTIF untuk peran Organisasi & Rencana Komitmen Bantuan.

Membuat 3 organisasi demo fiktif, beberapa wilayah 'Perlu dibantu', dan
beberapa rencana komitmen bantuan termasuk 1 pasangan rencana yang sengaja
tumpang tindih (wilayah + jenis sama dalam <= 7 hari dari 2 lembaga berbeda).

PERINGATAN: Seluruh akun dan data di skrip ini adalah DATA DEMO FIKTIF
hanya untuk pengujian lokal. Jangan gunakan di lingkungan produksi.
Jalankan: python scripts/seed_demo_organisasi.py
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from tangguh import config, db  # noqa: E402

DEMO_ORGS = [
    {
        "username": "ngo_harapan",
        "password": "demo_org_password_1",
        "nama_lembaga": "[FIKTIF] Yayasan Harapan Bangsa",
        "org_type": "lembaga_ngo",
        "org_contact": "0811-0000-0101 (Fiktif)",
    },
    {
        "username": "relawan_sigap",
        "password": "demo_org_password_2",
        "nama_lembaga": "[FIKTIF] Komunitas Relawan Sigap",
        "org_type": "relawan",
        "org_contact": "0811-0000-0202 (Fiktif)",
    },
    {
        "username": "csr_nusantara",
        "password": "demo_org_password_3",
        "nama_lembaga": "[FIKTIF] CSR Nusantara Peduli",
        "org_type": "swasta",
        "org_contact": "0811-0000-0303 (Fiktif)",
    },
]


def main():
    db.init_db()
    org_ids = {}
    for org in DEMO_ORGS:
        existing = db.get_user_by_username(org["username"])
        if existing:
            org_ids[org["username"]] = existing["id"]
            print(f"  SKIP organisasi (sudah ada): {org['username']}")
        else:
            uid = db.create_organization_user(
                org["username"],
                org["password"],
                org["nama_lembaga"],
                org["org_type"],
                org["org_contact"],
            )
            org_ids[org["username"]] = uid
            print(f"  BUAT organisasi fiktif: {org['nama_lembaga']} (username: {org['username']})")

    # Pastikan ada beberapa wilayah 'Perlu dibantu' jika DB masih kosong
    existing_reports = db.list_reports()
    if len(existing_reports) == 0:
        demo_reports = [
            {
                "nama": "[DATA DEMO FIKTIF] Warga Korong Gadang",
                "nik": "1375011501901001",
                "provinsi": "Sumatera Barat",
                "kabupaten": "Kota Padang",
                "kecamatan": "Kuranji",
                "desa": "Korong Gadang",
                "deskripsi": "[DATA DEMO FIKTIF] Kerusakan berat pascabanjir",
                "kerusakan_final": "berat",
                "kebutuhan_mendesak": ["makanan", "air_bersih"],
                "status_bantuan": "belum",
                "skor_urgensi": 9,
                "status": "terverifikasi",
            },
            {
                "nama": "[DATA DEMO FIKTIF] Warga Limau Manis",
                "nik": "1375011501901002",
                "provinsi": "Sumatera Barat",
                "kabupaten": "Kota Padang",
                "kecamatan": "Pauh",
                "desa": "Limau Manis",
                "deskripsi": "[DATA DEMO FIKTIF] Atap rusak sedang",
                "kerusakan_final": "sedang",
                "kebutuhan_mendesak": ["hunian", "kesehatan"],
                "status_bantuan": "belum",
                "skor_urgensi": 7,
                "status": "terverifikasi",
            },
        ]
        for rep in demo_reports:
            rid = db.insert_report(rep, [], "lolos")
            print(f"  BUAT laporan demo fiktif: {rid} ({rep['desa']})")

    # Buat rencana komitmen bantuan fiktif (1 pasangan sengaja tumpang tindih <= 7 hari)
    d1 = (datetime.now() + timedelta(days=2)).date().isoformat()
    d2 = (datetime.now() + timedelta(days=4)).date().isoformat()
    d3 = (datetime.now() + timedelta(days=5)).date().isoformat()

    existing_plans = db.list_aid_plans()
    if len(existing_plans) == 0:
        plans = [
            {
                "org_id": org_ids["ngo_harapan"],
                "wilayah_level": "nagari",
                "wilayah_nama": "Korong Gadang",
                "kecamatan": "Kuranji",
                "jenis": "makanan",
                "perkiraan_jumlah": "100",
                "satuan": "paket sembako",
                "tanggal_rencana": d1,
                "status": "direncanakan",
                "catatan": "[DATA DEMO FIKTIF] Rencana distribusi gelombang 1",
            },
            {
                "org_id": org_ids["relawan_sigap"],
                "wilayah_level": "nagari",
                "wilayah_nama": "Korong Gadang",
                "kecamatan": "Kuranji",
                "jenis": "makanan",
                "perkiraan_jumlah": "60",
                "satuan": "paket sembako",
                "tanggal_rencana": d2,
                "status": "direncanakan",
                "catatan": "[DATA DEMO FIKTIF] Sengaja tumpang tindih <= 7 hari dengan NGO Harapan",
            },
            {
                "org_id": org_ids["csr_nusantara"],
                "wilayah_level": "nagari",
                "wilayah_nama": "Baringin",
                "kecamatan": "Lubuk Kilangan",
                "jenis": "air_bersih",
                "perkiraan_jumlah": "5000",
                "satuan": "liter",
                "tanggal_rencana": d3,
                "status": "dilaksanakan",
                "catatan": "[DATA DEMO FIKTIF] Tangki air bersih",
            },
        ]
        for pl in plans:
            pid = db.insert_aid_plan(pl)
            print(f"  BUAT rencana demo fiktif #{pid}: {pl['wilayah_nama']} ({pl['jenis']}) tgl {pl['tanggal_rencana']}")
    else:
        print(f"  SKIP rencana (sudah ada {len(existing_plans)} rencana di DB).")

    print("\nSelesai seed demo organisasi fiktif.")


if __name__ == "__main__":
    main()
