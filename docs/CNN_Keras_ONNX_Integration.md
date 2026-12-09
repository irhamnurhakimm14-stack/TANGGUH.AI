# Integrasi CNN Keras Solok V3 ke TANGGUH.AI

## Konversi model
1. Buka `notebooks/convert_keras_solok_v3_to_onnx.ipynb` di Google Colab.
2. Jalankan instalasi Keras 3.15.1, ONNX, dan ONNX Runtime. Restart runtime jika diminta.
3. Upload `TANGGUH_AI_CNN_Export.zip`.
4. Notebook memuat model melalui Keras 3.15.1 + PyTorch backend dan mengekspor ONNX melalui `Model.export(format="onnx")`.
5. Notebook memuat artefak yang sama dalam proses TensorFlow Keras terpisah, membandingkan hasilnya dengan PyTorch Keras, lalu menguji parity PyTorch Keras ↔ ONNX Runtime.
6. Bundle baru dibuat jika parity lintas-backend dan parity ONNX lulus. Hasilnya `TANGGUH_AI_CNN_ONNX_Bundle.zip` yang berisi ONNX, classes, metadata, parity report, dan SHA-256.
7. Periksa seluruh metadata dan parity report sebelum memasang artefak ke `models/solok_v3_keras_onnx/`.

## Kontrak inference
Input RGB NHWC 160×256 dengan piksel float32 0..255. Rescaling MobileNetV2 `x/127.5 - 1` sudah tertanam di model. Output Softmax sudah ada di dalam graph. Backend menerapkan rata-rata probabilitas foto asli dan horizontal flip. Jangan menormalisasi foto secara eksternal atau menerapkan Softmax kedua kali.

## Evaluasi
Metrik 5-fold OOF pada ekspor training merupakan cross-validation gabungan dari model-model fold, bukan skor test independen untuk satu file model final. Uji file final pada holdout group-isolated sebelum mempertimbangkan Production; periksa recall Rusak Berat secara khusus. Keputusan akhir tetap pada petugas/admin.

## Batas integrasi
- Repository adalah fork `irhamnurhakimm14-stack/TANGGUH.AI`, bukan upstream `itsnai/TANGGUH.AI`.
- Semua perubahan dikerjakan pada fork. Eksperimen berada di `feat/cnn-solok-v3`.
- Vercel Production menggunakan branch `main`. Jangan merge, promote Preview, atau mengubah Production tanpa persetujuan eksplisit.
- Neon Preview memakai branch `preview/feat/cnn-solok-v3`, terpisah dari Neon Production.
- Dataset training 546 gambar tidak perlu diimpor ke Neon.
- Jangan commit foto laporan, data pribadi, dataset training, file `.keras`, atau secrets ke repository.
