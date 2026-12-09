# Integrasi CNN Keras Solok V3 ke TANGGUH.AI

## Konversi model
1. Buka `notebooks/convert_keras_solok_v3_to_onnx.ipynb` di Google Colab.
2. Jalankan cell instalasi, restart runtime jika diminta, lalu jalankan ulang dari awal.
3. Upload `TANGGUH_AI_CNN_Export.zip` hasil ekspor training.
4. Notebook memuat model melalui Keras 3.15.1 + PyTorch backend, menjalankan parity terhadap TensorFlow Keras di proses terpisah, lalu mengekspor ONNX melalui API `Model.export(format="onnx")`.
5. Pastikan kedua parity check lulus. Notebook membuat `TANGGUH_AI_CNN_ONNX_Bundle.zip` dengan ONNX, classes, metadata, parity report, dan SHA-256.
6. Periksa metadata dan SHA-256 sebelum memasang artefak pada `models/solok_v3_keras_onnx/`.

## Kontrak inference
Input RGB NHWC 160×256, float32 piksel 0..255. Rescaling MobileNetV2 telah tertanam dalam model. Output telah melalui Softmax. Inference menjalankan rata-rata probabilitas gambar asli dan horizontal flip. Jangan menormalisasi gambar secara eksternal atau menerapkan Softmax dua kali.

## Evaluasi
Metrik 5-fold OOF dari ekspor training merupakan cross-validation gabungan dari lima model fold, bukan skor test independen untuk satu file model final. Evaluasi file model final pada holdout group-isolated sebelum mempertimbangkan Production; periksa recall Rusak Berat secara khusus. Keputusan akhir tetap pada petugas/admin.

## Batas integrasi
- Repository yang dipakai adalah fork `irhamnurhakimm14-stack/TANGGUH.AI`, bukan upstream `itsnai/TANGGUH.AI`.
- Eksperimen berada di `feat/cnn-solok-v3`. Vercel Production menggunakan `main`.
- Jangan merge ke `main`, promote Preview, atau mengubah Production tanpa persetujuan eksplisit.
- Neon Preview branch `preview/feat/cnn-solok-v3` terpisah dari Neon Production. Dataset training 546 foto tidak diimpor ke database.
- Jangan commit foto laporan, data pribadi, dataset training, file `.keras`, atau secrets ke repository.
