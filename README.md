> **Catatan repository & deployment:** Repository ini adalah fork milik `irhamnurhakimm14-stack` dari upstream `itsnai/TANGGUH.AI`. Semua perubahan proyek dikerjakan pada fork ini, bukan upstream. Vercel Production menggunakan branch `main`; eksperimen CNN dilakukan pada `feat/cnn-solok-v3` dan diuji melalui Preview. Jangan merge atau promote ke Production tanpa persetujuan eksplisit.

# TANGGUH.AI

Aplikasi web pendataan kerusakan rumah pascabencana (Kab. Solok) dengan tiga fungsi AI:

| Pendekatan | Modul | Fungsi |
|---|---|---|
| **Symbolic AI / Rule-Based Expert System** | `tangguh/knowledge_base.py`, `inference_engine.py`, `explanation_engine.py` | Aturan IF-THEN, inferensi fakta, prioritas aturan, jejak aturan, alasan, dan rekomendasi tindak lanjut |
| **Predictive AI / CNN** | `tangguh/ml/predict_cnn.py` | MobileNetV2 ONNX: foto → Rusak Ringan / Sedang / Berat (rekomendasi awal) |
| **Generative AI** | `tangguh/llm.py` | Ringkasan situasi dari data **terverifikasi**; fakta angka dirender dari database |

Alur: Input laporan → Rule-Based Expert System → CNN MobileNetV2 → **verifikasi petugas/admin** → data terverifikasi → ringkasan teks opsional.
Expert System dan CNN hanya memberi temuan/rekomendasi; keputusan akhir selalu pada manusia.

Stack: Python, Flask, SQLite/PostgreSQL, PyTorch + Torchvision untuk pelatihan MobileNetV2, ONNX Runtime untuk inferensi CNN, dan Gemini API opsional untuk ringkasan teks.

## 1. Menjalankan (tanpa training dulu)

```bash
git clone https://github.com/irhamnurhakimm14-stack/TANGGUH.AI.git && cd TANGGUH.AI
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env            # opsional: isi GEMINI_API_KEY
python run.py                   # buka http://127.0.0.1:5000
```

Aplikasi tetap dapat dipakai tanpa artefak CNN dengan penilaian kategori secara manual. Tanpa API key Gemini, ringkasan teks menggunakan template.

## 2. Data

Taruh file asli di `data/raw/` (**folder ini di-gitignore: berisi NIK warga, jangan di-commit**).

```bash
# a) Periksa data dengan Rule-Based, hasil CSV di data/laporan_validasi/
python scripts/check_data.py --file data/raw/DATA_BENCANA_LAMPIRAN_SK_KONFIRMASI.xlsx \
   --sheet "LAMPIRAN UJI PUBLIK" --rekap data/rekap_solok_2025.csv \
   --compare data/raw/DATA_BENCANA_LAMPIRAN_SKAutoRecovered.xlsx

# b) Isi database demo dari data resmi (status terverifikasi) untuk dashboard & ringkasan
python scripts/seed_db.py --file data/raw/DATA_BENCANA_LAMPIRAN_SK_KONFIRMASI.xlsx --reset
```

File yang dipakai:
- Rule-Based: `DATA_BENCANA_LAMPIRAN_SK_KONFIRMASI.xlsx` (data utama), `data/rekap_solok_2025.csv` (rekap agregat, aman di-commit), `Hasil_Sandingan_Dukcapil_-_DPRKPP.xls` (pembanding NIK).
- CNN: `solok_dataset_colab_v3_bersih.zip` (manifest `labels.csv` dan foto pada `images_enhanced/`).

## 3. Dataset foto + training CNN

Dataset yang dipakai untuk eksperimen CNN saat ini adalah `solok_dataset_colab_v3_bersih.zip`:
- `labels.csv` berisi 546 foto berlabel: 305 Rusak Ringan, 101 Rusak Sedang, dan 140 Rusak Berat.
- Foto yang dipakai berada di `images_enhanced/`; file yang tidak tercantum dalam `labels.csv` tidak ikut dilatih.
- `split_group` digunakan agar foto yang berasal dari rumah/rekaman yang sama tidak tersebar ke train, validation, dan test.
- Catatan kualitas data: label mengikuti kategori yang tercatat pada dokumen sumber, bukan anotasi ahli independen. Resolusi median foto sekitar 199 × 131 piksel. Generalisasi ke wilayah lain perlu diuji dengan data eksternal.

Pelatihan menggunakan MobileNetV2 CNN dengan transfer learning. Jalankan dari laptop/Colab GPU:

```bash
pip install -r requirements-cnn.txt
python -m tangguh.ml.train_solok_v3 --zip solok_dataset_colab_v3_bersih.zip \
  --epochs-head 12 --epochs-ft 15 --batch-size 16 \
  --out-dir models/solok_v3_cnn
```

Atau buka `notebooks/train_solok_v3_cnn.ipynb` di Google Colab. Notebook akan meminta ZIP dataset, melatih model, mengevaluasi test set, lalu mengunduh artefak.

Keluaran pelatihan meliputi `damage_mobilenetv2.onnx`, `classes.json`, `metadata.json`, `metrics.json`, confusion matrix, dan prediksi tiap foto test. Simpan artefak pada `models/solok_v3_cnn/` agar aplikasi dapat memakainya. **Jangan mencantumkan accuracy sebelum training selesai dan hasil test set tersedia.** Laporkan accuracy bersama macro-F1, recall per kelas, dan confusion matrix.

Skor softmax digunakan sebagai sinyal untuk meminta pemeriksaan manual; skor tersebut bukan probabilitas yang sudah terkalibrasi. CNN tetap hanya memberi rekomendasi awal, bukan keputusan resmi tingkat kerusakan.

## 3A. Eksperimen optimasi CNN Solok V3 (disarankan)

Untuk eksperimen optimasi lanjutan, gunakan notebook notebooks/optimize_solok_v3_cnn.ipynb dan skrip tangguh/ml/train_solok_v3_v2.py.

Perubahan metodologi dari baseline:
- Memakai foto asli (images/) sebagai input utama; versi images_enhanced/ tetap tersedia untuk eksperimen pembanding.
- Menggunakan split manifest hasil eksperimen pertama agar train/validation/test tetap identik dan tidak ada split_group yang berpindah antar-set.
- Membandingkan EfficientNet-B0 dan MobileNetV3-Large, keduanya CNN pretrained ImageNet.
- Menjaga rasio aspek gambar dengan square padding, bukan meregangkan objek ke persegi.
- Sampling seimbang berdasarkan kelas sekaligus grup rumah agar grup dengan beberapa foto tidak mendominasi.
- Memilih model berdasarkan macro-F1 validation; test set baru dievaluasi sekali setelah pemilihan model.

Notebook meminta dua ZIP: dataset V3 bersih dan ZIP hasil training baseline (untuk membaca split_manifest.csv). Hasil akhir berada di models/solok_v3_cnn_v2/, termasuk damage_cnn_best.onnx, metadata, hasil evaluasi, confusion matrix, serta prediksi test.

Jangan mengubah label atau memindahkan foto test ke train hanya untuk menaikkan angka. Jika performa masih rendah, lakukan audit label bersama petugas/ahli dan kumpulkan lebih banyak foto per kelas serta sumber bencana yang beragam. Tidak ada arsitektur atau jumlah epoch yang menjamin angka akurasi tertentu.

## 4. Gemini untuk ringkasan teks (opsional)

Klasifikasi foto laporan dilakukan oleh CNN MobileNetV2 melalui ONNX Runtime. Gemini API hanya opsional untuk menyusun urutan/ringkasan naratif dari data laporan yang sudah terverifikasi. Untuk fitur ringkasan teks tersebut, buat API key di https://aistudio.google.com/apikey lalu isi `GEMINI_API_KEY` di `.env`. Jika key tidak tersedia atau kuota habis, aplikasi menggunakan ringkasan template.

## 5. Tes

```bash
python -m pytest -q
```

## 6. Fitur Pemantauan Bantuan & Urgensi Pascabencana

Branch `feature/pemantauan-bantuan` menambahkan mesin aturan pemantauan distribusi bantuan.

### Mesin Aturan (`tangguh/bantuan_rules.py`)

| ID Aturan | Kondisi | Tindakan |
|---|---|---|
| `STATUS_BELUM_TETAPI_ADA_BANTUAN` | `status_bantuan = belum` tapi ada catatan bantuan | Peringatan: Status tidak konsisten |
| `STATUS_CUKUP_TETAPI_ADA_KEBUTUHAN` | `status_bantuan = cukup` tapi ada kebutuhan mendesak | Peringatan: Mungkin ada yang belum terpenuhi |
| `STATUS_DIBANTU_TANPA_RINCIAN` | `status_bantuan = sebagian/cukup` tapi tidak ada rincian pemberi | Peringatan: Rincian bantuan dibutuhkan |
| `OVERLAP_BANTUAN` | 2 laporan 1 KK, kategori bantuan sama, beda donor, selang ≤ 7 hari | Flag "Potensi Tumpang Tindih – Perlu Verifikasi" |

### Skor Urgensi (0–10)

| Faktor | Poin |
|---|---|
| Kerusakan berat/hanyut | +4–5 |
| Kerusakan sedang | +2 |
| Kerusakan ringan | +1 |
| Kelompok rentan (balita/lansia/hamil/disabilitas/luka) | +1 per jenis (maks 3) |
| Kebutuhan mendesak > 2 jenis belum terpenuhi | +1 |
| Belum ada bantuan terkonfirmasi | +1–2 |

### Akun Demo

| Role | Username | Password |
|---|---|---|
| Admin | `admin` | `admin123` |
| Petugas | `petugas` | `petugas123` |

### Seed Data Demo

```bash
python scripts/seed_demo_bantuan.py
```

Membuat 12 laporan fiktif mencakup: pasangan tumpang tindih, lokasi belum menerima bantuan, berbagai tingkat urgensi, dan berbagai wilayah — untuk demonstrasi dashboard `/admin/pemantauan-bantuan`.

### Menjalankan Aplikasi

```bash
python run.py          # buka http://127.0.0.1:5000
```

## 7. Deployment Vercel & Database Terpusat (Cloud)

Aplikasi TANGGUH.AI telah dilengkapi konfigurasi serverless Vercel (`vercel.json` dan `api/index.py`) serta dukungan database terpusat (PostgreSQL):

### Menghubungkan ke Database Terpusat (Supabase / Neon.tech / PostgreSQL)
1. Buat database PostgreSQL gratis di [Supabase](https://supabase.com) atau [Neon](https://neon.tech).
2. Salin *Connection URI* database Anda, contoh:
   ```text
   DATABASE_URL=postgresql://postgres.xxx:password@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres
   ```
3. Masukkan `DATABASE_URL` ke:
   - **Lokal:** File `.env` (otomatis dibaca oleh sistem).
   - **Vercel:** Dashboard Proyek $\rightarrow$ **Settings** $\rightarrow$ **Environment Variables** $\rightarrow$ Tambahkan `DATABASE_URL`.
4. Tabel dan akun demo otomatis dimigrasi dan diinisialisasi saat aplikasi pertama kali berjalan.
5. Bila `DATABASE_URL` tidak disetel, aplikasi otomatis memakai SQLite lokal (`data/tangguh.sqlite3`).

### Deploy ke Vercel
1. Hubungkan repository GitHub ini (`https://github.com/irhamnurhakimm14-stack/TANGGUH.AI`) ke akun [Vercel](https://vercel.com).
2. Di Vercel, framework otomatis mendeteksi konfigurasi `vercel.json` (`@vercel/python`).
3. Seluruh navigasi internal antar halaman terhubung mulus tanpa error 404 melalui URL rewrite.

## 8. Pembagian kerja bertiga + alur GitHub

| Orang | Tanggung jawab | File utama |
|---|---|---|
| A (Data & Rule-Based) | aturan validasi, `check_data`, tes rules | `tangguh/rules.py`, `batch.py`, `tests/` |
| B (CNN) | ekstrak dataset, bersihkan label, training, evaluasi | `tangguh/ml/`, `notebooks/` |
| C (Web & LLM) | tampilan sesuai Figma, integrasi, prompt LLM | `app/`, `tangguh/llm.py` |

Alur aman: `main` selalu bisa jalan. Tiap orang bikin branch (`git checkout -b fitur-rules`), commit kecil, push, buka Pull Request, gabungkan setelah teman cek.
**Jangan pernah commit** `data/raw/`, `.env`, `uploads/`, atau file `.sqlite3` (sudah di `.gitignore`).
Jangan commit ZIP dataset atau foto mentah. Artefak `.onnx` yang dibutuhkan deployment harus berada pada `models/solok_v3_keras_onnx/` setelah parity check lulus.

## 7. Struktur

```
app/            Flask: routes + templates + css
tangguh/        rules.py, batch.py, data_loader.py, db.py, llm.py, ml/{train_solok_v3,predict_cnn}.py
scripts/        check_data.py, seed_db.py
tests/          pytest
data/raw/       (lokal) file asli;  data/rekap_solok_2025.csv rekap agregat
models/         (lokal) hasil training
```


## 3B. Ekspor model MobileNetV2 Keras ke ONNX

Model `model_kerusakan_rumah.keras` telah diekspor langsung dari TensorFlow 2.21.0 ke ONNX. Hasil parity ONNX Runtime yang dilaporkan pengguna pada 546 input menunjukkan maximum absolute error `1.9371509552001953e-06` dan mean absolute error `2.780390200597463e-07`, dengan toleransi `0.001` (PASS).

Kontrak runtime berada di `models/solok_v3_keras_onnx/metadata.json` dan `classes.json`. Model menerima RGB NHWC `160×256×3`, float32 rentang 0–255; rescaling `x/127.5 - 1` sudah tertanam di dalam graph. Output berisi tiga probabilitas Softmax dengan urutan Rusak Ringan, Rusak Sedang, Rusak Berat. Tidak ada normalisasi ImageNet eksternal atau horizontal-flip TTA pada konfigurasi runtime ini.

Artefak ONNX yang digunakan aplikasi bernama `damage_kerusakan_rumah.onnx` di `models/`; kontrak kelas dan metadata berada di `models/solok_v3_keras_onnx/`. Periksa checksum `model_sha256.txt` setelah file dipasang. Hasil parity mengukur kesetaraan numerik model, bukan akurasi klasifikasi; keputusan akhir tetap pada verifikator manusia. Lihat `docs/CNN_Keras_ONNX_Integration.md`.
