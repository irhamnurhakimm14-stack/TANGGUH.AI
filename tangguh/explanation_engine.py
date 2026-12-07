"""Explanation layer for human-readable conclusions from the expert system."""

from __future__ import annotations


EXPLANATIONS = {
    "missing_required": {
        "message": "{label} wajib diisi.",
        "explanation": "Sistem menemukan bahwa salah satu elemen wajib pada laporan belum memiliki nilai.",
        "recommendation": "Lengkapi kolom tersebut atau minta petugas mengonfirmasi bahwa data memang tidak tersedia.",
    },
    "nik_non_numeric": {
        "message": "NIK hanya boleh berisi angka.",
        "explanation": "Nilai NIK berisi karakter selain angka setelah pembersihan format ringan.",
        "recommendation": "Periksa kembali NIK pada sumber dokumen; jangan menebak atau membuat digit pengganti.",
    },
    "nik_length": {
        "message": "NIK harus 16 digit, terdeteksi {actual_length} digit.",
        "explanation": "Panjang NIK tidak sesuai dengan format identitas 16 digit.",
        "recommendation": "Cocokkan kembali seluruh digit NIK dengan dokumen sumber.",
    },
    "nik_province": {
        "message": "Kode provinsi NIK {province} di luar wilayah ({allowed_description}). Cek domisili.",
        "explanation": "Dua digit awal NIK tidak termasuk wilayah yang sedang menjadi cakupan pemeriksaan. Ini bukan bukti bahwa pelapor tidak berdomisili di lokasi bencana.",
        "recommendation": "Periksa domisili dan lokasi kejadian. Jangan menolak laporan hanya karena kode provinsi NIK berbeda.",
    },
    "nik_birth_date": {
        "message": "Tanggal lahir pada NIK tidak valid.",
        "explanation": "Komponen tanggal lahir yang dibaca dari NIK tidak membentuk tanggal kalender yang valid.",
        "recommendation": "Verifikasi digit tanggal lahir pada dokumen identitas.",
    },
    "nik_sequence": {
        "message": "4 digit terakhir NIK 0000 (nomor urut tidak sah).",
        "explanation": "Empat digit nomor urut pada NIK bernilai 0000.",
        "recommendation": "Periksa ulang nomor identitas pada dokumen sumber.",
    },
    "kk_format": {
        "message": "Nomor KK harus 16 digit angka.",
        "explanation": "Nomor Kartu Keluarga kosong setelah pembersihan format, bukan angka, atau tidak berjumlah 16 digit.",
        "recommendation": "Cocokkan nomor KK dengan dokumen sumber sebelum laporan diteruskan.",
    },
    "gps_format": {
        "message": "Format koordinat tidak dikenali. Contoh: 0.95393 S 100.62134 E",
        "explanation": "Sistem tidak dapat mengurai koordinat menjadi pasangan lintang dan bujur.",
        "recommendation": "Masukkan koordinat dalam format lintang-bujur yang dapat dibaca, lalu periksa kembali titik pada peta.",
    },
    "gps_outside_indonesia": {
        "message": "Koordinat ({lat:.5f}, {lon:.5f}) di luar Indonesia.",
        "explanation": "Titik koordinat berada di luar kotak batas geografis Indonesia yang digunakan sistem.",
        "recommendation": "Periksa urutan lintang-bujur, tanda utara/selatan/timur/barat, dan sumber titik lokasi.",
    },
    "gps_outside_sumbar": {
        "message": "Koordinat ({lat:.5f}, {lon:.5f}) di luar Sumatera Barat.",
        "explanation": "Titik koordinat berada di Indonesia, tetapi di luar batas geografis Sumatera Barat yang dipakai pada pemeriksaan ini.",
        "recommendation": "Konfirmasi apakah lokasi memang berada di luar Sumatera Barat. Jika cakupan laporan nasional, gunakan konfigurasi pemeriksaan nasional.",
    },
    "unknown_damage": {
        "message": "Kategori kerusakan '{category_raw}' tidak dikenal.",
        "explanation": "Nilai kategori kerusakan tidak cocok dengan daftar kategori yang dikenali sistem.",
        "recommendation": "Pilih kategori yang tersedia atau minta admin meninjau nilai sumber sebelum menetapkan kategori.",
    },
    "handling_mismatch": {
        "message": "Kerusakan '{category_raw}' biasanya ditangani Relokasi, bukan Rehabilitasi.",
        "explanation": "Kombinasi kerusakan berat/hanyut dengan penanganan rehabilitasi tidak sesuai dengan pola aturan yang tercatat.",
        "recommendation": "Tandai untuk pemeriksaan petugas/admin. Aturan ini hanya indikator ketidaksesuaian, bukan penetapan kebijakan atau keputusan relokasi.",
    },
    "nik_equals_kk": {
        "message": "NIK dan Nomor KK identik; kemungkinan salah input.",
        "explanation": "Nilai NIK dan nomor KK pada laporan sama persis setelah normalisasi digit.",
        "recommendation": "Periksa kembali kedua kolom terhadap dokumen sumber.",
    },
    "duplicate_nik": {
        "message": "Terindikasi duplikat dari laporan {ref_id} (NIK yang sama).",
        "explanation": "NIK laporan saat ini sama dengan NIK pada laporan pembanding.",
        "recommendation": "Bandingkan lokasi, waktu kejadian, foto, dan identitas laporan. Jangan menghapus laporan secara otomatis.",
    },
    "duplicate_kk": {
        "message": "Terindikasi duplikat dari laporan {ref_id} (Nomor KK yang sama).",
        "explanation": "Nomor KK sama dengan laporan pembanding. Kesamaan KK saja belum membuktikan duplikasi karena satu keluarga dapat memiliki beberapa rumah atau laporan.",
        "recommendation": "Periksa identitas pemilik, titik lokasi, dan bukti kerusakan sebelum menyimpulkan duplikasi.",
    },
    "duplicate_name_location": {
        "message": "Terindikasi duplikat dari laporan {ref_id} (nama dan lokasi yang mirip).",
        "explanation": "Nama memiliki kemiripan tinggi dan lokasi desa/jorong sama dengan laporan pembanding.",
        "recommendation": "Bandingkan dokumen dan foto; pertimbangkan variasi ejaan nama sebelum menetapkan duplikasi.",
    },
    "duplicate_location_description": {
        "message": "Terindikasi duplikat dari laporan {ref_id} (lokasi dan deskripsi yang sangat mirip).",
        "explanation": "Laporan memiliki lokasi sama dan deskripsi kerusakan yang sangat mirip.",
        "recommendation": "Periksa waktu kejadian, titik rumah, dan foto untuk memastikan laporan bukan kerusakan berbeda di lokasi yang sama.",
    },
    "duplicate_photo": {
        "message": "Terindikasi duplikat dari laporan {ref_id} (foto kerusakan yang sama).",
        "explanation": "Nama file foto sama dengan laporan pembanding; kondisi ini dapat menjadi indikasi penggunaan foto yang sama.",
        "recommendation": "Bandingkan konten foto atau hash berkas sebelum menetapkan duplikasi.",
    },
}


def explain_findings(findings: list[dict]) -> list[dict]:
    """Tambahkan pesan, alasan, saran, dan ID aturan agar keputusan dapat diaudit."""
    explained = []
    for finding in findings:
        item = dict(finding)
        key = item.pop("explanation_key", "unknown")
        params = item.pop("params", {})
        template = EXPLANATIONS.get(key, {
            "message": item.get("code", "Temuan aturan."),
            "explanation": "Aturan sistem mendeteksi kondisi yang perlu ditinjau.",
            "recommendation": "Periksa data sumber dan lakukan verifikasi manusia.",
        })
        item["message"] = template["message"].format(**params)
        item["explanation"] = template["explanation"]
        item["recommendation"] = template["recommendation"]
        # Message tampil di template lama; sertakan penjelasan ringkas di sana
        # agar manfaat Explanation Engine terlihat tanpa memutus kompatibilitas UI.
        item["message"] = (
            f'{item["message"]} Alasan: {item["explanation"]} '
            f'Tindakan: {item["recommendation"]}'
        )
        explained.append(item)
    return explained
