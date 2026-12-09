# Integrasi CNN Keras Solok V3 ke TANGGUH.AI

## Konversi model
1. Buka notebook `notebooks/convert_keras_solok_v3_to_onnx.ipynb` di Google Colab menggunakan runtime baru.
2. Jalankan cell instalasi, restart runtime, lalu jalankan ulang dari awal.
3. Upload `TANGGUH_AI_CNN_Export.zip` hasil ekspor training.
4. Pastikan parity Keras/ONNX berstatus lulus. Notebook akan menghasilkan `TANGGUH_AI_CNN_ONNX_Bundle.zip`.
5. Periksa `metadata.json`, `parity_report.json`, dan SHA-256 sebelum memasang artefak ke `models/solok_v3_keras_onnx/`.

Model input adalah RGB NHWC 160×256 dengan piksel 0..255. Rescaling MobileNetV2 sudah tertanam. Output sudah Softmax. Backend menerapkan rata-rata prediksi foto asli dan horizontal flip. Jangan menormalisasi gambar lagi dan jangan menerapkan Softmax kedua kali.

## Evaluasi
Metrik 5-fold OOF di ekspor training adalah metrik cross-validation gabungan dari model-model fold. Metrik tersebut bukan hasil test independen dari satu file model final yang diekspor. Uji model final pada holdout group-isolated sebelum mempertimbangkan Production. Recall Rusak Berat harus dievaluasi secara khusus. Keputusan akhir klasifikasi tetap pada petugas/admin.

## Batas integrasi
- Repository yang dipakai adalah fork `irhamnurhakimm14-stack/TANGGUH.AI`, bukan upstream `itsnai/TANGGUH.AI`.
- Eksperimen berada di `feat/cnn-solok-v3`. Production Vercel menggunakan `main`.
- Jangan menggabungkan eksperimen ke `main`, mempromosikan Preview, atau mengubah Vercel Production tanpa persetujuan eksplisit.
- Neon hanya menyimpan laporan/foto aplikasi. Dataset training 546 gambar tidak diimpor ke database.
- Jangan commit foto, dataset, file `.keras`, CSV warga, atau secret ke repository.
