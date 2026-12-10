# TANGGUH.AI

Aplikasi web pendataan kerusakan rumah pascabencana dengan validasi simbolik, analisis foto, dan ringkasan berbantuan AI:

| Pendekatan | Modul | Fungsi |
|---|---|---|
| **Symbolic AI / Expert System** | `tangguh/knowledge_base.py`, `inference_engine.py`, `explanation_engine.py` | Knowledge Base IF-THEN, inferensi fakta, prioritas aturan, penjelasan alasan dan rekomendasi |
| **Visual AI** | `tangguh/ml/predict.py`, `tangguh/llm.py` | Lokal: model CLIP+LR bila artefak dan dependensi tersedia. Vercel Preview: Gemini Vision dengan taksonomi severity MEDIC sebagai referensi (rekomendasi awal, bukan CNN fine-tuned MEDIC). |
| **Generative** | `tangguh/llm.py` | Ringkasan situasi dari data **terverifikasi** (Gemini gratis, angka dicek terhadap database) |

Alur: Input laporan → Expert System (validasi aturan) + Visual AI (rekomendasi foto) → **verifikasi petugas/admin** → data terverifikasi → ringkasan LLM.
Expert System dan model visual hanya memberi temuan/rekomendasi; keputusan akhir selalu manusia.

Dokumentasi arsitektur expert system: `docs/RULE_BASED_EXPERT_SYSTEM.md`.

Stack: Python, Flask, SQLite untuk lokal, PostgreSQL Neon untuk cloud, Gemini API atau Vercel AI Gateway. Visual AI hanya memberi rekomendasi; keputusan akhir tetap manusia.

## 1. Menjalankan (tanpa training dulu)

```bash
git clone https://github.com/itsnai/TANGGUH.AI.git && cd TANGGUH.AI
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env            # opsional: isi GEMINI_API_KEY
python run.py                   # buka http://127.0.0.1:5000
```

Aplikasi tetap dapat dipakai tanpa layanan Visual AI; petugas/admin menentukan kategori secara manual. Di Vercel, analisis foto memakai Gemini Vision melalui AI Gateway bila OIDC tersedia.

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
- CNN: `REKAP_DATA_VERIFIKASI_4-6_JANUARI_2026_2.pdf` (train/val/test) dan `REKAPITULASI_DATA_BENCANA_AROSUKA...pdf` (uji eksternal).

## 3. Dataset lokal dan model CLIP

```bash
pip install -r requirements-local.txt
# Artefak CLIP+Logistic Regression disimpan di models/clip_lr.joblib.
# Dependensi CLIP/Transformers hanya untuk inferensi lokal; jangan dipasang ke Vercel tanpa mengukur ukuran bundle/runtime.
python run.py
```

Model CLIP lokal yang ada menggunakan dua kelas rekomendasi (Ringan vs Sedang/Berat). Model ini tidak menentukan keputusan akhir.

## 4. Dataset MEDIC

Notebook training resmi: `notebooks/train_medic_colab.ipynb`. Notebook mengunduh `QCRI/MEDIC` dari Hugging Face dan memakai split train/dev/test yang disediakan dataset, dengan tiga label severity: `little_or_none`, `mild`, dan `severe`. `little_or_none` tidak otomatis dipetakan ke Rusak Ringan karena dapat berarti tidak ada kerusakan; hasil tersebut meminta verifikasi manual. `mild` dan `severe` hanya dipetakan secara perkiraan ke Sedang dan Berat.

**Penting tentang ZIP foto yang dikirim untuk proyek:** arsip berisi 119 file JPG tanpa berkas label/annotations. Karena tidak ada label yang bisa dipasangkan secara terverifikasi, foto tersebut tidak digunakan untuk supervised training. Notebook memakai data resmi MEDIC yang memiliki label.

MEDIC mencakup beragam bencana dan objek, bukan hanya rumah di Indonesia. Hasil training lintas sumber hanya rekomendasi awal; evaluasi eksternal pada foto bangunan Indonesia tetap diperlukan. Lisensi MEDIC CC BY-NC-SA 4.0 membatasi penggunaan ke non-komersial dan memerlukan atribusi.

Catatan integrasi: Vercel Preview saat ini menganalisis foto menggunakan Gemini Vision dengan taksonomi MEDIC sebagai referensi prompt. Itu **bukan** model CNN yang sudah di-fine-tune dari ZIP pengguna atau dari notebook di atas. Hasil CNN baru dapat menggantikannya setelah training benar-benar dijalankan, dievaluasi, dan artefak model dipasang pada runtime inferensi yang sesuai.

## 5. Gemini / AI Gateway

Buat API key di https://aistudio.google.com/apikey → isi `GEMINI_API_KEY` di `.env`.
Nama model di `GEMINI_MODEL` bisa berubah; bila error 404, cek nama model terbaru di dokumentasi Gemini.
Jika gagal/kuota habis, aplikasi otomatis memakai ringkasan template.

## 6. Tes

```bash
python -m pytest -q
```

## 7. Pembagian kerja bertiga + alur GitHub

| Orang | Tanggung jawab | File utama |
|---|---|---|
| A (Data & Rule-Based) | aturan validasi, `check_data`, tes rules | `tangguh/rules.py`, `batch.py`, `tests/` |
| B (CNN) | ekstrak dataset, bersihkan label, training, evaluasi | `tangguh/ml/`, `notebooks/` |
| C (Web & LLM) | tampilan sesuai Figma, integrasi, prompt LLM | `app/`, `tangguh/llm.py` |

Alur aman: `main` selalu bisa jalan. Tiap orang bikin branch (`git checkout -b fitur-rules`), commit kecil, push, buka Pull Request, gabungkan setelah teman cek.
**Jangan pernah commit** `data/raw/`, `.env`, `uploads/`, atau file `.sqlite3` (sudah di `.gitignore`).
Model `.keras` jangan di repo; simpan di Google Drive.

## 8. Struktur

```
app/            Flask: routes + templates + css
tangguh/        rules.py, batch.py, data_loader.py, db.py, llm.py, ml/{extract_dataset,train,predict}.py
scripts/        check_data.py, seed_db.py
tests/          pytest
data/raw/       (lokal) file asli;  data/rekap_solok_2025.csv rekap agregat
models/         (lokal) hasil training
```
