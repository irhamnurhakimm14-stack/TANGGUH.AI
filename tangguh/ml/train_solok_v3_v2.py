"""Improved CNN experiment for Solok V3 with a fixed, group-isolated split.

Compares EfficientNet-B0 and MobileNetV3-Large using ImageNet transfer learning.
Selects the candidate on validation macro-F1 only; the test set is evaluated once.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageOps, ImageFile
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import models, transforms

ImageFile.LOAD_TRUNCATED_IMAGES = True
CLASSES = ["ringan", "sedang", "berat"]
DISPLAY = {"ringan": "Rusak Ringan", "sedang": "Rusak Sedang", "berat": "Rusak Berat"}
RAW_TO_CLASS = {"Rusak Ringan": "ringan", "Rusak Sedang": "sedang", "Rusak Berat": "berat"}
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
FILL = (128, 128, 128)


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def extract_zip(zip_path: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        root = destination.resolve()
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"Path tidak aman di ZIP: {member.filename}")
        archive.extractall(destination)
    matches = list(destination.rglob("labels.csv"))
    if not matches:
        raise FileNotFoundError("labels.csv tidak ditemukan dalam ZIP dataset.")
    return matches[0].parent


def resolve_split_manifest(path: Path) -> Path:
    if path.is_file():
        return path
    if path.is_dir():
        matches = list(path.rglob("split_manifest.csv"))
        if matches:
            return matches[0]
    raise FileNotFoundError(f"split_manifest.csv tidak ditemukan: {path}")


def load_fixed_splits(dataset_dir: Path, split_manifest: Path, image_source: str):
    labels_path = dataset_dir / "labels.csv"
    labels = pd.read_csv(labels_path)
    required_labels = {"image_path", "original_image_path", "label", "split_group"}
    required_split = {"image_path", "class_name", "split_group", "split"}
    if required_labels - set(labels.columns):
        raise ValueError(f"Kolom labels.csv kurang: {sorted(required_labels - set(labels.columns))}")

    split = pd.read_csv(resolve_split_manifest(split_manifest))
    if required_split - set(split.columns):
        raise ValueError(f"Kolom split manifest kurang: {sorted(required_split - set(split.columns))}")
    if split["image_path"].duplicated().any():
        raise ValueError("split_manifest berisi image_path duplikat.")

    data = split.merge(
        labels[["image_path", "original_image_path", "label", "split_group"]],
        on=["image_path", "split_group"],
        how="left",
        validate="one_to_one",
    )
    if len(data) != len(split) or data["label"].isna().any():
        raise ValueError("Ada baris split yang tidak cocok dengan labels.csv.")
    data["target"] = data["label"].map(RAW_TO_CLASS)
    if data["target"].isna().any() or not data["target"].eq(data["class_name"]).all():
        raise ValueError("Label pada split manifest tidak cocok dengan labels.csv.")
    if image_source == "original":
        data["file"] = data["original_image_path"]
    else:
        data["file"] = data["image_path"]

    data["path"] = data["file"].map(lambda item: str((dataset_dir / item).resolve()))
    missing = [p for p in data["path"] if not Path(p).is_file()]
    if missing:
        raise FileNotFoundError(f"{len(missing)} foto tidak ditemukan. Contoh: {missing[:5]}")

    expected = {"train", "validation", "test"}
    if set(data["split"].unique()) != expected:
        raise ValueError(f"Split wajib tepat train/validation/test, ditemukan: {data['split'].unique()}")

    groups = {name: set(frame["split_group"]) for name, frame in data.groupby("split")}
    for left, right in (("train", "validation"), ("train", "test"), ("validation", "test")):
        if groups[left] & groups[right]:
            raise AssertionError(f"Kebocoran split_group: {left} dan {right}")

    for name in ("train", "validation", "test"):
        part = data[data["split"] == name]
        if set(part["target"].unique()) != set(CLASSES):
            raise ValueError(f"Split {name} tidak mencakup semua kelas.")
    return data


class SquarePad:
    """Preserve photo aspect ratio; do not stretch house geometry to a square."""
    def __init__(self, size: int):
        self.size = size

    def __call__(self, image: Image.Image) -> Image.Image:
        return ImageOps.pad(
            image.convert("RGB"),
            (self.size, self.size),
            method=Image.Resampling.LANCZOS,
            color=FILL,
            centering=(0.5, 0.5),
        )


class DamageDataset(Dataset):
    def __init__(self, frame: pd.DataFrame, transform):
        self.frame = frame.reset_index(drop=True)
        self.transform = transform
        self.class_to_idx = {name: idx for idx, name in enumerate(CLASSES)}

    def __len__(self):
        return len(self.frame)

    def __getitem__(self, index):
        row = self.frame.iloc[index]
        with Image.open(row["path"]) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        return self.transform(image), self.class_to_idx[row["target"]]


def make_loaders(data, size: int, batch: int, workers: int, seed: int):
    train_tf = transforms.Compose([
        SquarePad(size),
        transforms.RandomHorizontalFlip(p=0.5),
        transforms.RandomRotation(degrees=5, fill=FILL),
        transforms.RandomAffine(
            degrees=0, translate=(0.025, 0.025), scale=(0.96, 1.04), fill=FILL
        ),
        transforms.ColorJitter(brightness=0.08, contrast=0.08, saturation=0.06, hue=0.01),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])
    eval_tf = transforms.Compose([
        SquarePad(size),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])

    parts = {name: data[data["split"] == name].reset_index(drop=True)
             for name in ("train", "validation", "test")}
    train = parts["train"]

    # Balance by class AND by source group. A group with four photos should not
    # automatically count four times as much as a group with one photo.
    groups_per_class = train.groupby("target")["split_group"].nunique().to_dict()
    images_per_group = train.groupby("split_group").size().to_dict()
    weights = [
        1.0 / (groups_per_class[row["target"]] * images_per_group[row["split_group"]])
        for _, row in train.iterrows()
    ]
    generator = torch.Generator().manual_seed(seed)
    sampler = WeightedRandomSampler(
        weights=torch.as_tensor(weights, dtype=torch.double),
        num_samples=len(train),
        replacement=True,
        generator=generator,
    )

    cuda = torch.cuda.is_available()
    common = {"batch_size": batch, "num_workers": workers, "pin_memory": cuda}
    loaders = {
        "train": DataLoader(DamageDataset(parts["train"], train_tf), sampler=sampler, **common),
        "validation": DataLoader(DamageDataset(parts["validation"], eval_tf), shuffle=False, **common),
        "test": DataLoader(DamageDataset(parts["test"], eval_tf), shuffle=False, **common),
    }
    return loaders, parts


def build_model(name: str):
    if name == "efficientnet_b0":
        model = models.efficientnet_b0(weights=models.EfficientNet_B0_Weights.DEFAULT)
        model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(CLASSES))
        return model
    if name == "mobilenet_v3_large":
        model = models.mobilenet_v3_large(weights=models.MobileNet_V3_Large_Weights.DEFAULT)
        model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(CLASSES))
        return model
    raise ValueError(f"Arsitektur tidak dikenal: {name}")


def freeze_backbone(model):
    for parameter in model.features.parameters():
        parameter.requires_grad = False


def unfreeze_last_blocks(model, count: int):
    freeze_backbone(model)
    for block in model.features[-count:]:
        for parameter in block.parameters():
            parameter.requires_grad = True


def set_batch_norm_eval(model):
    for module in model.modules():
        if isinstance(module, nn.modules.batchnorm._BatchNorm):
            module.eval()


def evaluate(model, loader, device, criterion=None):
    model.eval()
    actual, predicted, all_probs, losses = [], [], [], []
    with torch.no_grad():
        for images, labels in loader:
            images = images.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            logits = model(images)
            if criterion is not None:
                losses.append(float(criterion(logits, labels).item()))
            probs = torch.softmax(logits, dim=1)
            actual.extend(labels.cpu().tolist())
            predicted.extend(probs.argmax(dim=1).cpu().tolist())
            all_probs.extend(probs.cpu().numpy().tolist())
    return {
        "loss": float(np.mean(losses)) if losses else None,
        "accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(f1_score(actual, predicted, labels=list(range(len(CLASSES))),
                                   average="macro", zero_division=0)),
        "actual": actual,
        "predicted": predicted,
        "probabilities": all_probs,
    }


def fit_phase(model, loaders, device, epochs, head_lr, backbone_lr, best_state,
              best_f1, best_loss, phase, patience=5):
    criterion = nn.CrossEntropyLoss(label_smoothing=0.04)
    head_params = list(model.classifier.parameters())
    backbone_params = [p for p in model.features.parameters() if p.requires_grad]
    param_groups = [{"params": head_params, "lr": head_lr}]
    if backbone_params:
        param_groups.append({"params": backbone_params, "lr": backbone_lr})

    optimizer = torch.optim.AdamW(param_groups, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="max", factor=0.5, patience=2
    )
    history, stale = [], 0

    for epoch in range(1, epochs + 1):
        model.train()
        set_batch_norm_eval(model)
        running, batches = 0.0, 0
        for images, labels in loaders["train"]:
            images = images.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(images), labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)
            optimizer.step()
            running += float(loss.item())
            batches += 1

        train_loss = running / max(batches, 1)
        val = evaluate(model, loaders["validation"], device, criterion)
        scheduler.step(val["macro_f1"])
        improved = (
            val["macro_f1"] > best_f1 + 1e-5
            or (abs(val["macro_f1"] - best_f1) <= 1e-5 and val["loss"] < best_loss)
        )
        if improved:
            best_f1, best_loss = val["macro_f1"], val["loss"]
            best_state = copy.deepcopy(model.state_dict())
            stale = 0
        else:
            stale += 1

        rec = {
            "phase": phase, "epoch": epoch, "train_loss": train_loss,
            "val_loss": val["loss"], "val_accuracy": val["accuracy"],
            "val_macro_f1": val["macro_f1"],
        }
        history.append(rec)
        print(
            f"{phase} {epoch:02d}/{epochs} | train_loss={train_loss:.4f} "
            f"| val_loss={val['loss']:.4f} | val_acc={val['accuracy']:.4f} "
            f"| val_macro_f1={val['macro_f1']:.4f}"
        )
        if stale >= patience:
            print(f"Early stopping pada fase {phase}.")
            break

    model.load_state_dict(best_state)
    return best_state, best_f1, best_loss, history


def export_onnx_and_check(model, out_path: Path, size: int, test_loader, device):
    import onnx
    import onnxruntime as ort

    model_cpu = copy.deepcopy(model).to("cpu").eval()
    dummy = torch.zeros(1, 3, size, size, dtype=torch.float32)
    torch.onnx.export(
        model_cpu, dummy, str(out_path),
        input_names=["image"], output_names=["logits"],
        dynamic_axes={"image": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17, dynamo=False,
    )
    onnx.checker.check_model(onnx.load(str(out_path)))

    session = ort.InferenceSession(str(out_path), providers=["CPUExecutionProvider"])
    max_diff = 0.0
    for images, _ in test_loader:
        source_logits = model_cpu(images).detach().numpy()
        onnx_logits = session.run(["logits"], {"image": images.numpy()})[0]
        max_diff = max(max_diff, float(np.max(np.abs(source_logits - onnx_logits))))
    print(f"Validasi ONNX selesai; perbedaan logit maksimum: {max_diff:.8f}")
    if max_diff > 1e-3:
        raise RuntimeError("Output ONNX berbeda terlalu jauh dari model PyTorch.")
    return max_diff


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True, help="ZIP solok_dataset_colab_v3_bersih.zip")
    ap.add_argument("--split-manifest", required=True,
                    help="split_manifest.csv dari hasil training baseline agar test set tetap sama")
    ap.add_argument("--work-dir", default="/content/solok_v3_training")
    ap.add_argument("--out-dir", default="models/solok_v3_cnn_v2")
    ap.add_argument("--image-source", choices=["original", "enhanced"], default="original")
    ap.add_argument("--architectures", nargs="+",
                    choices=["efficientnet_b0", "mobilenet_v3_large"],
                    default=["efficientnet_b0", "mobilenet_v3_large"])
    ap.add_argument("--epochs-head", type=int, default=10)
    ap.add_argument("--epochs-ft", type=int, default=15)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--image-size", type=int, default=224)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    seed_everything(args.seed)
    work = Path(args.work_dir)
    dataset_dir = extract_zip(Path(args.zip).resolve(), work / "dataset")
    fixed_split = resolve_split_manifest(Path(args.split_manifest).resolve())
    data = load_fixed_splits(dataset_dir, fixed_split, args.image_source)

    print("Dataset:", len(data), "foto")
    print("Distribusi kelas:", data["target"].value_counts().reindex(CLASSES).to_dict())
    for split_name in ("train", "validation", "test"):
        part = data[data["split"] == split_name]
        print(
            f"{split_name}: {len(part)} foto, {part['split_group'].nunique()} grup, "
            f"{part['target'].value_counts().reindex(CLASSES, fill_value=0).to_dict()}"
        )
    print("Split identik dengan baseline; tidak ada group overlap.")

    loaders, parts = make_loaders(
        data, args.image_size, args.batch_size, args.workers, args.seed
    )
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Device:", device)
    if device.type != "cuda":
        print("PERINGATAN: GPU tidak terdeteksi. Colab GPU disarankan.")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    candidate_rows, all_histories, candidate_models = [], {}, {}

    for arch in args.architectures:
        print(f"\\n===== Kandidat CNN: {arch} =====")
        seed_everything(args.seed)
        model = build_model(arch).to(device)
        freeze_backbone(model)
        best_state = copy.deepcopy(model.state_dict())
        best_f1, best_loss = -1.0, float("inf")
        history = []

        best_state, best_f1, best_loss, hist = fit_phase(
            model, loaders, device, args.epochs_head,
            head_lr=5e-4, backbone_lr=1e-5,
            best_state=best_state, best_f1=best_f1, best_loss=best_loss,
            phase="head",
        )
        history.extend(hist)

        # Fine-tune a limited portion of the CNN; keep BatchNorm statistics frozen.
        unfreeze_last_blocks(model, count=3)
        best_state, best_f1, best_loss, hist = fit_phase(
            model, loaders, device, args.epochs_ft,
            head_lr=1e-4, backbone_lr=1e-5,
            best_state=best_state, best_f1=best_f1, best_loss=best_loss,
            phase="fine_tune",
        )
        history.extend(hist)
        model.load_state_dict(best_state)
        model.eval()

        val = evaluate(model, loaders["validation"], device)
        candidate_rows.append({
            "architecture": arch,
            "val_accuracy": val["accuracy"],
            "val_macro_f1": val["macro_f1"],
            "val_loss": best_loss,
        })
        all_histories[arch] = history
        candidate_models[arch] = copy.deepcopy(best_state)
        torch.save(best_state, out / f"{arch}_best_state_dict.pth")
        print(f"Skor validasi {arch}: accuracy={val['accuracy']:.4f}, macro-F1={val['macro_f1']:.4f}")

    leaderboard = pd.DataFrame(candidate_rows).sort_values(
        ["val_macro_f1", "val_accuracy", "val_loss"],
        ascending=[False, False, True],
    ).reset_index(drop=True)
    leaderboard.to_csv(out / "candidate_validation.csv", index=False)
    print("\\nLEADERBOARD VALIDATION (test set belum disentuh):")
    print(leaderboard.to_string(index=False))

    selected_arch = str(leaderboard.iloc[0]["architecture"])
    print("\\nModel terpilih berdasarkan validation macro-F1:", selected_arch)
    selected = build_model(selected_arch).to(device)
    selected.load_state_dict(candidate_models[selected_arch])
    selected.eval()

    # Only now, after candidate selection, evaluate the fixed held-out test set once.
    test = evaluate(selected, loaders["test"], device)
    report = classification_report(
        test["actual"], test["predicted"],
        labels=list(range(len(CLASSES))),
        target_names=[DISPLAY[c] for c in CLASSES],
        output_dict=True, zero_division=0,
    )
    matrix = confusion_matrix(
        test["actual"], test["predicted"], labels=list(range(len(CLASSES)))
    )
    print("\\nHASIL FINAL TEST SET")
    print(classification_report(
        test["actual"], test["predicted"],
        labels=list(range(len(CLASSES))),
        target_names=[DISPLAY[c] for c in CLASSES],
        zero_division=0,
    ))
    print("Confusion matrix (baris=aktual, kolom=prediksi):")
    print(matrix)

    model_path = out / "damage_cnn_best.onnx"
    max_diff = export_onnx_and_check(
        selected, model_path, args.image_size, loaders["test"], device
    )
    metadata = {
        "model_name": f"{selected_arch} CNN (ImageNet transfer learning, Solok V3)",
        "architecture": selected_arch,
        "input_size": args.image_size,
        "input_layout": "NCHW",
        "image_source": args.image_source,
        "resize": "aspect-preserving square padding; no geometric stretching",
        "normalization": {"mean": list(MEAN), "std": list(STD)},
        "classes": CLASSES,
        "display_names": DISPLAY,
        "selection_metric": "validation macro-F1",
        "test_split": "fixed split_manifest.csv from baseline run",
        "onnx_max_abs_logit_difference_vs_pytorch": max_diff,
        "human_review": "CNN is a recommendation only; authorized staff make the final assessment.",
    }
    (out / "classes.json").write_text(json.dumps(CLASSES, indent=2), encoding="utf-8")
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (out / "training_history.json").write_text(
        json.dumps(all_histories, indent=2), encoding="utf-8"
    )

    split_copy = data[["image_path", "class_name", "split_group", "split"]].copy()
    split_copy.to_csv(out / "split_manifest.csv", index=False)

    preds = []
    test_frame = parts["test"].reset_index(drop=True)
    for idx, (actual, pred, probabilities) in enumerate(zip(
        test["actual"], test["predicted"], test["probabilities"]
    )):
        row = test_frame.iloc[idx]
        preds.append({
            "image_path": row["image_path"],
            "image_used": row["file"],
            "true_label": DISPLAY[CLASSES[actual]],
            "predicted_label": DISPLAY[CLASSES[pred]],
            "confidence": float(max(probabilities)),
        })
    pd.DataFrame(preds).to_csv(out / "test_predictions.csv", index=False)

    metrics = {
        "dataset": "solok_dataset_colab_v3_bersih",
        "image_source": args.image_source,
        "dataset_rows": int(len(data)),
        "split": {
            name: {
                "n": int((data["split"] == name).sum()),
                "groups": int(data.loc[data["split"] == name, "split_group"].nunique()),
                "class_counts": {
                    label: int(count)
                    for label, count in data.loc[data["split"] == name, "target"]
                        .value_counts().reindex(CLASSES, fill_value=0).to_dict().items()
                },
            } for name in ("train", "validation", "test")
        },
        "group_overlap": False,
        "candidate_validation": candidate_rows,
        "selected_architecture": selected_arch,
        "test": {
            "accuracy": test["accuracy"],
            "macro_f1": test["macro_f1"],
            "classification_report": report,
            "confusion_matrix": matrix.tolist(),
        },
        "limitations": [
            "Label mengikuti kategori pada dokumen sumber, bukan anotasi ahli independen.",
            "Foto memiliki resolusi asli yang rendah dan kualitas dokumentasi yang beragam.",
            "Data berasal dari wilayah dan sumber dokumentasi Solok; generalisasi ke lokasi lain belum dibuktikan.",
            "Tidak ada jaminan bahwa perubahan arsitektur meningkatkan akurasi; test set tetap dipertahankan untuk evaluasi yang jujur.",
        ],
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"\\nArtefak final tersedia di: {out.resolve()}")


if __name__ == "__main__":
    main()
