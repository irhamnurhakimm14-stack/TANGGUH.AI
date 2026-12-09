"""Train MobileNetV2 CNN on the cleaned Solok V3 dataset.

Input ZIP format:
  solok_dataset_colab_v3/labels.csv
  solok_dataset_colab_v3/images_enhanced/*.jpg

Labels are mapped to: ringan, sedang, berat.
Splitting is grouped by split_group to reduce duplicate/near-duplicate leakage.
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
from PIL import Image, ImageFile, ImageOps
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

ImageFile.LOAD_TRUNCATED_IMAGES = True

CLASSES = ["ringan", "sedang", "berat"]
RAW_TO_CLASS = {
    "Rusak Ringan": "ringan",
    "Rusak Sedang": "sedang",
    "Rusak Berat": "berat",
}
DISPLAY_NAMES = {
    "ringan": "Rusak Ringan",
    "sedang": "Rusak Sedang",
    "berat": "Rusak Berat",
}
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
SEED = 42


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


def safe_extract(zip_path: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        root = work_dir.resolve()
        for member in archive.infolist():
            target = (work_dir / member.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"Path tidak aman di ZIP: {member.filename}")
        archive.extractall(work_dir)

    candidates = list(work_dir.rglob("labels.csv"))
    for candidate in candidates:
        if candidate.parent.name == "solok_dataset_colab_v3":
            return candidate.parent
    raise FileNotFoundError(
        "labels.csv di folder solok_dataset_colab_v3 tidak ditemukan di ZIP."
    )


def load_manifest(dataset_dir: Path) -> pd.DataFrame:
    csv_path = dataset_dir / "labels.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Manifest tidak ditemukan: {csv_path}")

    df = pd.read_csv(csv_path)
    required = {"image_path", "label", "split_group"}
    missing_columns = required - set(df.columns)
    if missing_columns:
        raise ValueError(f"Kolom manifest tidak lengkap: {sorted(missing_columns)}")

    df = df.copy()
    df["class_name"] = df["label"].map(RAW_TO_CLASS)
    unknown = sorted(set(df.loc[df["class_name"].isna(), "label"].dropna().astype(str)))
    if unknown:
        raise ValueError(f"Ada label di luar 3 kelas yang diharapkan: {unknown}")

    df = df.dropna(subset=["image_path", "split_group", "class_name"]).reset_index(drop=True)
    df["image_path"] = df["image_path"].astype(str)
    df["split_group"] = df["split_group"].astype(str)
    df["path"] = df["image_path"].map(lambda value: str((dataset_dir / value).resolve()))

    missing_files = [path for path in df["path"] if not Path(path).is_file()]
    if missing_files:
        raise FileNotFoundError(
            f"{len(missing_files)} file pada labels.csv tidak ditemukan. Contoh: {missing_files[:5]}"
        )

    if df["image_path"].duplicated().any():
        raise ValueError("Ada image_path duplikat pada labels.csv.")
    if set(df["class_name"].unique()) != set(CLASSES):
        raise ValueError("Dataset harus berisi ketiga kelas: ringan, sedang, dan berat.")
    return df


def split_by_group(df: pd.DataFrame, seed: int):
    """Approx. 73/13/14 split. A split_group may appear in only one partition."""
    y = df["class_name"].map({name: idx for idx, name in enumerate(CLASSES)}).to_numpy()
    groups = df["split_group"].to_numpy()

    outer = StratifiedGroupKFold(n_splits=7, shuffle=True, random_state=seed)
    train_val_idx, test_idx = next(outer.split(np.zeros(len(df)), y, groups))
    train_val = df.iloc[train_val_idx].reset_index(drop=True)

    y_tv = train_val["class_name"].map({name: idx for idx, name in enumerate(CLASSES)}).to_numpy()
    g_tv = train_val["split_group"].to_numpy()
    inner = StratifiedGroupKFold(n_splits=6, shuffle=True, random_state=seed + 1)
    train_idx, val_idx = next(inner.split(np.zeros(len(train_val)), y_tv, g_tv))

    train = train_val.iloc[train_idx].reset_index(drop=True)
    val = train_val.iloc[val_idx].reset_index(drop=True)
    test = df.iloc[test_idx].reset_index(drop=True)

    partitions = [set(part["split_group"]) for part in (train, val, test)]
    if partitions[0] & partitions[1] or partitions[0] & partitions[2] or partitions[1] & partitions[2]:
        raise AssertionError("Kebocoran split_group terdeteksi.")
    return train, val, test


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
        image = self.transform(image)
        label = self.class_to_idx[row["class_name"]]
        return image, label


def make_loaders(train, val, test, image_size: int, batch_size: int, workers: int):
    train_tf = transforms.Compose([
        transforms.Resize((image_size, image_size)),
        transforms.RandomHorizontalFlip(p=0.5),
        transforms.RandomRotation(degrees=7),
        transforms.ColorJitter(brightness=0.12, contrast=0.12, saturation=0.08),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])
    eval_tf = transforms.Compose([
        transforms.Resize((image_size, image_size)),
        transforms.ToTensor(),
        transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])

    cuda = torch.cuda.is_available()
    kwargs = {
        "batch_size": batch_size,
        "num_workers": workers,
        "pin_memory": cuda,
    }
    loaders = {
        "train": DataLoader(DamageDataset(train, train_tf), shuffle=True, **kwargs),
        "val": DataLoader(DamageDataset(val, eval_tf), shuffle=False, **kwargs),
        "test": DataLoader(DamageDataset(test, eval_tf), shuffle=False, **kwargs),
    }
    return loaders


def build_model(pretrained: bool = True):
    weights = models.MobileNet_V2_Weights.DEFAULT if pretrained else None
    model = models.mobilenet_v2(weights=weights)
    in_features = model.classifier[1].in_features
    model.classifier[1] = nn.Linear(in_features, len(CLASSES))
    return model


def _freeze_batch_norm(model):
    for module in model.modules():
        if isinstance(module, nn.BatchNorm2d):
            module.eval()


def evaluate(model, loader, device, criterion=None):
    model.eval()
    losses = []
    actual, predicted = [], []
    probabilities = []
    with torch.no_grad():
        for images, labels in loader:
            images = images.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            logits = model(images)
            if criterion is not None:
                losses.append(float(criterion(logits, labels).item()))
            probs = torch.softmax(logits, dim=1)
            preds = probs.argmax(dim=1)
            actual.extend(labels.cpu().numpy().tolist())
            predicted.extend(preds.cpu().numpy().tolist())
            probabilities.extend(probs.cpu().numpy().tolist())
    return {
        "loss": float(np.mean(losses)) if losses else None,
        "accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(f1_score(actual, predicted, labels=range(len(CLASSES)), average="macro", zero_division=0)),
        "actual": actual,
        "predicted": predicted,
        "probabilities": probabilities,
    }


def train_phase(
    model,
    train_loader,
    val_loader,
    class_weights,
    device,
    epochs: int,
    learning_rate: float,
    phase_name: str,
    best_state,
    best_f1: float,
    patience: int = 5,
):
    criterion = nn.CrossEntropyLoss(weight=class_weights)
    optimizer = torch.optim.AdamW(
        [parameter for parameter in model.parameters() if parameter.requires_grad],
        lr=learning_rate,
        weight_decay=1e-4,
    )
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="max", factor=0.5, patience=2
    )
    best_loss = float("inf")
    best_phase_state = copy.deepcopy(best_state)
    no_improve = 0
    history = []

    for epoch in range(1, epochs + 1):
        model.train()
        _freeze_batch_norm(model)
        running_loss, batches = 0.0, 0
        for images, labels in train_loader:
            images = images.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            logits = model(images)
            loss = criterion(logits, labels)
            loss.backward()
            optimizer.step()
            running_loss += float(loss.item())
            batches += 1

        train_loss = running_loss / max(batches, 1)
        val_metrics = evaluate(model, val_loader, device, criterion)
        scheduler.step(val_metrics["macro_f1"])
        record = {
            "phase": phase_name,
            "epoch": epoch,
            "train_loss": train_loss,
            "val_loss": val_metrics["loss"],
            "val_accuracy": val_metrics["accuracy"],
            "val_macro_f1": val_metrics["macro_f1"],
            "learning_rate": optimizer.param_groups[0]["lr"],
        }
        history.append(record)
        print(
            f"{phase_name} {epoch:02d}/{epochs} | "
            f"train_loss={train_loss:.4f} | val_loss={val_metrics['loss']:.4f} | "
            f"val_acc={val_metrics['accuracy']:.4f} | val_macro_f1={val_metrics['macro_f1']:.4f}"
        )

        improved_global = val_metrics["macro_f1"] > best_f1 + 1e-6
        improved_phase = val_metrics["macro_f1"] > best_f1 + 1e-6 or (
            abs(val_metrics["macro_f1"] - best_f1) <= 1e-6 and val_metrics["loss"] < best_loss
        )
        if improved_phase:
            best_f1 = val_metrics["macro_f1"]
            best_loss = val_metrics["loss"]
            best_phase_state = copy.deepcopy(model.state_dict())
            if improved_global:
                best_state = copy.deepcopy(model.state_dict())
            no_improve = 0
        else:
            no_improve += 1

        if no_improve >= patience:
            print(f"Early stopping pada fase {phase_name}.")
            break

    model.load_state_dict(best_state)
    return best_state, best_f1, history


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--zip", dest="zip_path", default=None, help="ZIP dataset Solok V3 bersih.")
    parser.add_argument("--dataset-dir", default=None, help="Folder langsung yang berisi labels.csv.")
    parser.add_argument("--work-dir", default=".cache/solok_v3", help="Lokasi ekstraksi ZIP.")
    parser.add_argument("--out-dir", default="models/solok_v3_cnn")
    parser.add_argument("--epochs-head", type=int, default=12)
    parser.add_argument("--epochs-ft", type=int, default=15)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--image-size", type=int, default=224)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--unfreeze-blocks", type=int, default=3)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--no-pretrained", action="store_true")
    args = parser.parse_args()

    if not args.zip_path and not args.dataset_dir:
        parser.error("Isi salah satu: --zip atau --dataset-dir.")
    if args.zip_path and args.dataset_dir:
        parser.error("Gunakan --zip atau --dataset-dir, bukan keduanya.")
    if args.epochs_head < 1 or args.epochs_ft < 1:
        parser.error("Jumlah epoch harus minimal 1.")

    set_seed(args.seed)
    if args.dataset_dir:
        dataset_dir = Path(args.dataset_dir).resolve()
    else:
        dataset_dir = safe_extract(Path(args.zip_path).resolve(), Path(args.work_dir).resolve())

    df = load_manifest(dataset_dir)
    print("Jumlah foto berlabel:", len(df))
    print("Distribusi kelas:", df["class_name"].value_counts().reindex(CLASSES).to_dict())
    print("Jumlah split_group:", df["split_group"].nunique())

    train, val, test = split_by_group(df, args.seed)
    for label, part in (("train", train), ("validation", val), ("test", test)):
        counts = part["class_name"].value_counts().reindex(CLASSES, fill_value=0).to_dict()
        print(f"{label}: {len(part)} foto, {part['split_group'].nunique()} grup, {counts}")

    loaders = make_loaders(
        train, val, test, args.image_size, args.batch_size, args.workers
    )
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Device:", device)
    if device.type == "cpu":
        print("PERINGATAN: training CPU akan lebih lambat; GPU Colab disarankan.")

    train_counts = train["class_name"].value_counts().reindex(CLASSES, fill_value=0)
    weights_np = len(train) / (len(CLASSES) * train_counts.to_numpy(dtype=np.float32))
    class_weights = torch.tensor(weights_np, dtype=torch.float32, device=device)
    print("Class weights:", dict(zip(CLASSES, weights_np.round(4).tolist())))

    model = build_model(pretrained=not args.no_pretrained).to(device)
    for parameter in model.features.parameters():
        parameter.requires_grad = False

    best_state = copy.deepcopy(model.state_dict())
    best_f1 = -1.0
    history = []

    best_state, best_f1, phase_history = train_phase(
        model, loaders["train"], loaders["val"], class_weights, device,
        args.epochs_head, 1e-3, "head", best_state, best_f1
    )
    history.extend(phase_history)

    for parameter in model.features.parameters():
        parameter.requires_grad = False
    unfreeze_count = max(1, min(args.unfreeze_blocks, len(model.features)))
    for block in model.features[-unfreeze_count:]:
        for parameter in block.parameters():
            parameter.requires_grad = True
    for parameter in model.classifier.parameters():
        parameter.requires_grad = True

    best_state, best_f1, phase_history = train_phase(
        model, loaders["train"], loaders["val"], class_weights, device,
        args.epochs_ft, 1e-5, "fine_tune", best_state, best_f1
    )
    history.extend(phase_history)
    model.load_state_dict(best_state)
    model.to(device).eval()

    # Test set is evaluated once, after model selection on validation data.
    test_metrics = evaluate(model, loaders["test"], device)
    report = classification_report(
        test_metrics["actual"],
        test_metrics["predicted"],
        labels=list(range(len(CLASSES))),
        target_names=[DISPLAY_NAMES[name] for name in CLASSES],
        output_dict=True,
        zero_division=0,
    )
    matrix = confusion_matrix(
        test_metrics["actual"], test_metrics["predicted"], labels=list(range(len(CLASSES)))
    )
    print("\nHASIL TEST SET")
    print(classification_report(
        test_metrics["actual"],
        test_metrics["predicted"],
        labels=list(range(len(CLASSES))),
        target_names=[DISPLAY_NAMES[name] for name in CLASSES],
        zero_division=0,
    ))
    print("Confusion matrix (baris=label sebenarnya, kolom=prediksi):")
    print(matrix)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    model_cpu = model.to("cpu").eval()
    onnx_path = out_dir / "damage_mobilenetv2.onnx"
    dummy = torch.zeros(1, 3, args.image_size, args.image_size, dtype=torch.float32)
    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        input_names=["image"],
        output_names=["logits"],
        dynamic_axes={"image": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    import onnx
    onnx_model = onnx.load(str(onnx_path))
    onnx.checker.check_model(onnx_model)

    (out_dir / "classes.json").write_text(json.dumps(CLASSES, indent=2), encoding="utf-8")
    metadata = {
        "model_name": "MobileNetV2 CNN (ImageNet transfer learning, fine-tuned on Solok V3)",
        "architecture": "MobileNetV2",
        "input_size": args.image_size,
        "input_layout": "NCHW",
        "normalization": {"mean": list(IMAGENET_MEAN), "std": list(IMAGENET_STD)},
        "classes": CLASSES,
        "display_names": DISPLAY_NAMES,
        "recommended_review_policy": "AI output is a recommendation; final assessment remains with authorized human verifiers.",
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (out_dir / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")

    split_rows = []
    for split_name, part in (("train", train), ("validation", val), ("test", test)):
        for _, row in part.iterrows():
            split_rows.append({
                "image_path": row["image_path"],
                "class_name": row["class_name"],
                "split_group": row["split_group"],
                "split": split_name,
            })
    pd.DataFrame(split_rows).to_csv(out_dir / "split_manifest.csv", index=False)

    pred_rows = []
    for index, (actual, predicted, probs) in enumerate(zip(
        test_metrics["actual"], test_metrics["predicted"], test_metrics["probabilities"]
    )):
        row = test.iloc[index]
        pred_rows.append({
            "image_path": row["image_path"],
            "true_label": DISPLAY_NAMES[CLASSES[actual]],
            "predicted_label": DISPLAY_NAMES[CLASSES[predicted]],
            "confidence": float(max(probs)),
        })
    pd.DataFrame(pred_rows).to_csv(out_dir / "test_predictions.csv", index=False)

    metrics = {
        "dataset": "solok_dataset_colab_v3_bersih",
        "dataset_rows": int(len(df)),
        "dataset_class_counts": {
            DISPLAY_NAMES[c]: int(df["class_name"].eq(c).sum()) for c in CLASSES
        },
        "group_count": int(df["split_group"].nunique()),
        "split": {
            "seed": args.seed,
            "train": {"n": int(len(train)), "groups": int(train["split_group"].nunique())},
            "validation": {"n": int(len(val)), "groups": int(val["split_group"].nunique())},
            "test": {"n": int(len(test)), "groups": int(test["split_group"].nunique())},
            "group_overlap": False,
        },
        "model": metadata,
        "test": {
            "accuracy": test_metrics["accuracy"],
            "macro_f1": test_metrics["macro_f1"],
            "classification_report": report,
            "confusion_matrix": matrix.tolist(),
            "confusion_matrix_note": "Baris = label sebenarnya; kolom = prediksi model.",
        },
        "limitations": [
            "Label mengikuti kategori yang tercatat pada dokumen sumber dan belum merupakan anotasi ahli independen.",
            "Resolusi median foto pada dataset sekitar 199 x 131 piksel; kerusakan kecil dapat sulit terlihat.",
            "Dataset berasal dari dokumentasi wilayah Solok; generalisasi ke wilayah dan kondisi bencana lain belum dibuktikan.",
            "Hasil model merupakan rekomendasi awal, bukan keputusan resmi tingkat kerusakan bangunan.",
        ],
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"\nArtefak model dan evaluasi tersimpan di: {out_dir.resolve()}")
    print(f"ONNX: {onnx_path.resolve()}")


if __name__ == "__main__":
    main()
