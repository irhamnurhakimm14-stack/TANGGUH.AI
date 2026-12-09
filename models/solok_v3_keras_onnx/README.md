# TANGGUH.AI CNN Solok V3 ONNX Artifact

Place these files here after running the Colab conversion notebook:

- damage_kerusakan_rumah.onnx
- classes.json
- metadata.json

The exported model expects NHWC RGB 160x256, float32 pixels in 0..255,
internal MobileNetV2 rescaling, Softmax output, and horizontal-flip TTA.
Do not add external ImageNet normalization or apply Softmax a second time.

Do not commit the source dataset, original .keras model, report photos, or
personal information to the application repository. Only the reviewed ONNX
runtime artifact and its JSON metadata belong here.

OOF cross-validation metrics do not measure this single final model as an
independent held-out test. Evaluate it on a group-isolated holdout before
production use. Human verification remains the final authority.
