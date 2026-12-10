# TANGGUH.AI MobileNetV2 ONNX Artifact

## Required runtime files

The ONNX binary is stored at `models/damage_kerusakan_rumah.onnx`; the two contract files are stored in this directory:

- `classes.json` — ordered application labels: `ringan`, `sedang`, `berat`.
- `metadata.json` — input, preprocessing, output, and validation contract.

The application configuration points to `models/damage_kerusakan_rumah.onnx` for the ONNX binary and this directory for class and metadata files.

## Inference contract

- Input tensor: NHWC, `float32`, shape `[N, 160, 256, 3]`.
- Color order: RGB.
- Pixel range at model input: 0..255.
- Resize: bilinear to 160x256 (the backend adapter implements TensorFlow-style bilinear sampling).
- Do not apply external ImageNet normalization.
- The model contains Rescaling `x / 127.5 - 1`.
- Output is three Softmax probabilities in this order: Rusak Ringan, Rusak Sedang, Rusak Berat.
- Test-time augmentation is disabled; the application does not add a horizontal flip pass.

## Reported conversion parity

The user reported TensorFlow 2.21.0 vs ONNX Runtime parity on 546 images:

- Maximum absolute error: `1.9371509552001953e-06`.
- Mean absolute error: `2.780390200597463e-07`.
- Tolerance: `0.001`.
- Result: **PASS**.

These are parity measurements supplied from the Colab run. They demonstrate close numerical agreement for those shared input tensors, not model classification accuracy or generalization quality.

## Safety and deployment

CNN predictions are preliminary recommendations, not official damage assessments. Human verification remains required. Keep the original `.keras` file and source dataset out of the application repository.
