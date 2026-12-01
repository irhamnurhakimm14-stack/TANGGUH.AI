# Revisi progress report TANGGUH.AI

## Rule-Based
- rules.py: validasi format NIK/KK, kelengkapan, GPS, konsistensi, dan duplikasi. Pencocokan lokasi menggunakan provinsi, kabupaten, kecamatan, desa. Laporan arsip, draft, ditolak dan duplikat tidak menjadi pembanding aktif.
- Kode error meminta perbaikan; warning meminta pemeriksaan; lolos bukan autentikasi Dukcapil. Tidak ada penghapusan otomatis.
- Panduan web menampilkan tabel IF–THEN dan kode aturan.

## Eksperimen CNN
SmallCNN 3 blok konvolusi (16/32/64), 64x64 RGB, AdamW, class-weighted cross entropy, 12 epoch. Pemilihan checkpoint berdasarkan macro F1 validasi; epoch terbaik 11 (0.349393). Data 581 foto asli: train 228, val 46, test internal 46, Arosuka eksternal 261. Split dipisahkan berdasarkan grup dan hash eksak; label draft dan near-duplicate belum diverifikasi ahli. Seed 42.

| Evaluasi | Akurasi | Macro F1 | Akurasi baseline mayoritas |
|---|---:|---:|---:|
| Internal test | 13.04% | 0.0984 | 56.52% |
| Arosuka eksternal | 34.10% | 0.3037 | 56.32% |

Confusion matrix (baris aktual; kolom prediksi; ringan, sedang, berat):
- Internal [[1,6,19],[2,0,6],[6,1,5]]
- External [[28,24,95],[8,8,28],[6,11,53]]

CNN belum layak dipakai sebagai rekomendasi operasional. CLIP ViT-B/32 + LR pada eksperimen terdahulu dua kelas (75.56% accuracy, macro F1 0.7545) memakai task/split berbeda sehingga bukan perbandingan head-to-head. Jalankan `python scripts/train_smallcnn_3class.py solok_dataset_colab_v2.zip --out cnn_results` setelah memasang requirements-local.txt. Dataset privat tidak dipublikasi. Bobot dan metrik lengkap tersedia sebagai artefak eksperimen terpisah. Vercel masih manual.

## Monitoring bantuan
- Admin menetapkan kebutuhan per kejadian, wilayah lengkap, barang dan satuan.
- Petugas mencatat rencana atau realisasi dari organisasi sosial, komunitas/relawan, CSR, donatur, pemerintah. Referensi per donor+kebutuhan unik; cek bukti manusia tetap diperlukan.
- Diterima dan komitmen disetujui tidak dijumlahkan ganda. Menunggu hanya proyeksi.
- Sisa belum teralokasi = max(0, kebutuhan - diterima - komitmen).
- Potensi kelebihan = max(0, diterima + komitmen + menunggu - kebutuhan).
- Admin verifikasi bukti, alasan dan konfirmasi. Sistem menampilkan alternatif wilayah pada kejadian/barang/satuan yang sama, tidak mengalihkan bantuan sendiri.
- Ringkasan bantuan deterministik; LLM membantu mengurutkan agregat kerusakan anonim. Tidak mengirim identitas donatur/korban ke API.
- Demo hanya data fiktif per browser, cookie terbatas; integrasi PostgreSQL tersedia pada level kode tetapi belum diuji dengan database live. Jangan gunakan untuk data nyata. Gemini live belum terverifikasi.
