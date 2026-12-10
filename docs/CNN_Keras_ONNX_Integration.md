# Integrasi MobileNetV2 Keras ke TANGGUH.AI melalui ONNX

## Artefak runtime

Aplikasi memuat model dari:

`models/damage_kerusakan_rumah.onnx`

Artefak pendamping (berada di `models/solok_v3_keras_onnx/`):

- `classes.json`: daftar label internal yang berurutan, yaitu `ringan`, `sedang`, `berat`.
- `metadata.json`: kontrak input, preprocessing, output, dan catatan validasi.
- `model_sha256.txt`: checksum model ONNX untuk memverifikasi file sebelum dipasang.

Jangan commit dataset foto, foto laporan warga, file sumber `.keras`, kredensial, atau data pribadi.

## Kontrak inferensi

| Parameter | Nilai |
|---|---|
| Arsitektur | MobileNetV2 |
| Input | NHWC `[N, 160, 256, 3]` |
| Tipe data | `float32` |
| Warna | RGB |
| Rentang piksel | 0–255 |
| Resize backend | TensorFlow-style bilinear, 160×256 |
| Normalisasi eksternal | Tidak ada |
| Preprocessing internal | Rescaling `x / 127.5 - 1` |
| Output | 3 probabilitas Softmax |
| Urutan kelas | Rusak Ringan, Rusak Sedang, Rusak Berat |
| Test-time augmentation | Nonaktif |

Jangan melakukan normalisasi ImageNet di luar model dan jangan menerapkan Softmax kedua kali. Adapter inferensi membaca kontrak ini melalui `metadata.json`.

## Konversi dan parity yang dilaporkan

Model sumber `model_kerusakan_rumah.keras` dimuat dengan backend TensorFlow 2.21.0 lalu diekspor langsung ke ONNX. Pengujian parity yang dilaporkan dari Google Colab menggunakan 546 input bersama:

- Maximum absolute error: `1.9371509552001953e-06`.
- Mean absolute error: `2.780390200597463e-07`.
- Tolerance: `0.001`.
- Status: **PASS**.

Angka di atas berasal dari hasil Colab yang diberikan pengguna dan belum dijalankan ulang oleh CI repository. Parity membuktikan kesetaraan numerik TensorFlow–ONNX pada input yang diuji; parity bukan metrik akurasi klasifikasi.

## Integrasi aplikasi

Modul `tangguh/ml/predict_cnn.py` sudah menangani:

1. Pembacaan foto dan konversi RGB.
2. Resize sesuai metadata model.
3. Inferensi menggunakan ONNX Runtime CPU.
4. Pembacaan output Softmax tanpa Softmax kedua.
5. Pengembalian label, confidence, dan probabilitas per kelas.

Jika artefak tidak tersedia atau tidak valid, aplikasi tetap menggunakan proses penilaian manual. Skor Softmax bukan probabilitas terkalibrasi; ambang 0.60 hanya sinyal untuk meminta pemeriksaan manual.

## Batas deployment

- Target perubahan: fork `irhamnurhakimm14-stack/TANGGUH.AI`, branch eksperimen `feat/cnn-solok-v3`.
- Jangan mengubah branch `main`, Vercel Production, atau Neon Production tanpa persetujuan eksplisit.
- Jangan menganggap model layak mengambil keputusan resmi; keputusan akhir tetap pada verifikator manusia.
