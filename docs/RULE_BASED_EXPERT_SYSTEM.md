# Rule-Based Expert System TANGGUH.AI

## Mengapa bukan sekadar if-else?

Validasi sederhana yang hanya memeriksa kondisi di dalam fungsi memang merupakan otomasi berbasis aturan. Pada implementasi ini, aturan domain dipisahkan dari program yang menjalankannya sehingga arsitekturnya menjadi expert system berbasis pengetahuan (symbolic AI):

1. **Knowledge Base** menyimpan aturan IF-THEN secara deklaratif.
2. **Inference Engine** mengevaluasi fakta laporan dan memilih aturan yang terpenuhi.
3. **Explanation Engine** menerangkan alasan serta tindakan yang disarankan untuk setiap kesimpulan.

Fact extraction tetap menggunakan kode Python untuk mengubah input mentah menjadi fakta terstruktur. Keputusan domain kemudian diambil oleh mesin inferensi melalui aturan di Knowledge Base, bukan melalui rangkaian if-else yang tersebar di fungsi validasi.

## Struktur implementasi

| File | Tanggung jawab |
|---|---|
| tangguh/rules_utils.py | Normalisasi teks, digit, koordinat, dan kategori kerusakan |
| tangguh/knowledge_base.py | Definisi aturan IF-THEN, prioritas, dan kelompok aturan eksklusif |
| tangguh/inference_engine.py | Evaluasi kondisi, pencocokan fakta, urutan prioritas, dan kesimpulan |
| tangguh/explanation_engine.py | Pesan, alasan, rekomendasi, dan jejak rule_id |
| tangguh/expert_system.py | Fact extraction dan orkestrasi validasi |
| tangguh/rules.py | Facade kompatibilitas untuk route Flask dan pemrosesan batch |

## Alur inferensi

**Laporan mentah → normalisasi & ekstraksi fakta → Knowledge Base → Inference Engine → Explanation Engine → temuan untuk petugas/admin**

Contoh sederhana:

- Fakta: NIK tersedia, semua karakternya angka, tetapi jumlah digit bukan 16.
- Aturan: IF NIK tersedia AND numerik AND panjang tidak valid THEN keluarkan temuan NIK_PANJANG.
- Kesimpulan: laporan mendapat peringatan kesalahan format NIK.
- Penjelasan: sistem memberi tahu jumlah digit yang ditemukan dan menyarankan pencocokan dengan dokumen sumber.

## Kelompok aturan yang tersedia

| Kelompok | Contoh aturan | Hasil |
|---|---|---|
| Kelengkapan | Field wajib belum diisi | KOSONG |
| NIK | Format, panjang, kode provinsi, tanggal lahir, nomor urut | NIK_* |
| Nomor KK | Harus 16 digit numerik | KK_FORMAT |
| Koordinat | Format, batas Indonesia, batas Sumatera Barat | GPS_* |
| Konsistensi | Kategori kerusakan dan pola penanganan | KONSISTENSI_PENANGANAN |
| Identitas | NIK identik dengan nomor KK | NIK_SAMA_KK |
| Duplikasi | NIK, KK, kemiripan nama/lokasi/deskripsi, foto | DUP_* |

Aturan duplikasi mempunyai prioritas. Untuk satu laporan pembanding, sistem memilih alasan terkuat menurut urutan: NIK, KK, nama + lokasi, lokasi + deskripsi, foto. Sistem tidak menghapus atau menolak laporan otomatis.

## Kontrak hasil

Setiap temuan mempertahankan atribut yang dipakai aplikasi lama:

- code, level, field, message
- ref_id bila berkaitan dengan laporan pembanding

Expert system menambahkan:

- rule_id: identitas aturan yang menghasilkan kesimpulan
- explanation: alasan aturan aktif
- recommendation: tindakan tindak lanjut untuk pemeriksa

Dengan demikian, keputusan dapat ditelusuri kembali ke aturan yang memicunya. Petugas dan admin tetap menjadi pengambil keputusan akhir. Peringatan domisili, kesamaan KK, dan pola penanganan tidak boleh digunakan sebagai penolakan otomatis.

## Pengujian

Jalankan perintah **python -m pytest -q**.

Tes mencakup kompatibilitas fungsi lama, validasi NIK/KK/GPS, konsistensi, prioritas duplikasi, aturan deklaratif, dan keluaran explanation engine.
