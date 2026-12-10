import pandas as pd

from tangguh.ml.train_solok_v3 import split_by_group


def test_group_split_keeps_groups_separate_and_all_classes_present():
    rows = []
    for label in ("ringan", "sedang", "berat"):
        for group_number in range(14):
            group = f"{label}-house-{group_number}"
            # Two images from the same source group must remain in one split.
            for image_number in range(2):
                rows.append({
                    "class_name": label,
                    "split_group": group,
                    "image_path": f"{group}-{image_number}.jpg",
                })
    frame = pd.DataFrame(rows)

    train, validation, test = split_by_group(frame, seed=42)
    partitions = [set(part["split_group"]) for part in (train, validation, test)]

    assert not partitions[0] & partitions[1]
    assert not partitions[0] & partitions[2]
    assert not partitions[1] & partitions[2]
    for part in (train, validation, test):
        assert set(part["class_name"].unique()) == {"ringan", "sedang", "berat"}
