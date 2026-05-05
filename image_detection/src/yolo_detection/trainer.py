import logging
from pathlib import Path

import yaml
from ultralytics import YOLO

logger = logging.getLogger(__name__)


def build_dataset(detected_ships_dir: Path, dataset_dir: Path) -> Path:
    """
    Aggregate all per-image subdirs from detected_ships_dir into a single flat
    dataset directory (images/ + labels/ with symlinks) and write dataset.yaml.
    """
    images_out = dataset_dir / "images"
    labels_out = dataset_dir / "labels"
    images_out.mkdir(parents=True, exist_ok=True)
    labels_out.mkdir(parents=True, exist_ok=True)

    found = 0
    for subdir in sorted(detected_ships_dir.iterdir()):
        if not subdir.is_dir():
            continue
        images_src = subdir / "images"
        labels_src = subdir / "labels"
        if not (images_src.exists() and labels_src.exists()):
            continue
        for img in images_src.iterdir():
            link = images_out / img.name
            if not link.exists():
                link.symlink_to(img.resolve())
        for lbl in labels_src.iterdir():
            link = labels_out / lbl.name
            if not link.exists():
                link.symlink_to(lbl.resolve())
        found += 1

    if not found:
        raise FileNotFoundError(f"No image/label pairs found in {detected_ships_dir}")

    dataset_cfg = {
        "path": str(dataset_dir.resolve()),
        "train": "images",
        "val": "images",
        "nc": 1,
        "names": ["ship"],
    }
    dataset_path = dataset_dir / "dataset.yaml"
    with open(dataset_path, "w") as f:
        yaml.dump(dataset_cfg, f, default_flow_style=False)

    logger.info("Dataset built: %d scene(s) → %s", found, dataset_path)
    return dataset_path


def train(
    base_model_path: Path,
    dataset_yaml: Path,
    runs_dir: Path,
    epochs: int = 50,
    img_size: int = 640,
) -> Path:
    """Fine-tune base model on the ship detection dataset."""
    model = YOLO(str(base_model_path))
    model.train(
        data=str(dataset_yaml),
        epochs=epochs,
        imgsz=img_size,
        project=str(runs_dir),
        name="train",
        exist_ok=True,
        # SAR imagery has no colour information — disable colour augmentation
        hsv_h=0.0,
        hsv_s=0.0,
        hsv_v=0.1,
        # Geometric augmentation is useful for SAR (rotation-invariant targets)
        fliplr=0.5,
        flipud=0.5,
        degrees=45.0,
        patience=20,
    )
    best = runs_dir / "train" / "weights" / "best.pt"
    logger.info("Best weights saved to: %s", best)
    return best
