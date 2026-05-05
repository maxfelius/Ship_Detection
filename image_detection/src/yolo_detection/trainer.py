import logging
from pathlib import Path

import numpy as np
import rasterio
import yaml
from PIL import Image
from ultralytics import YOLO

logger = logging.getLogger(__name__)

TIFF_SUFFIXES = {".tif", ".tiff"}


def _geotiff_to_png(tiff_path: Path, png_path: Path) -> None:
    """
    Convert a float32 GeoTIFF to a normalised uint8 PNG that PIL/YOLO can read.
    Uses the 2nd–98th percentile of valid (non-zero) pixels per band.
    Single-band images are replicated to 3 channels.
    """
    with rasterio.open(tiff_path) as ds:
        n = min(ds.count, 3)
        raw = [ds.read(i + 1).astype(np.float32) for i in range(n)]

    if len(raw) == 1:
        raw = raw * 3  # replicate to RGB

    normalised = []
    for band in raw:
        valid = band[(band != 0) & np.isfinite(band)]
        if valid.size == 0:
            normalised.append(np.zeros(band.shape, dtype=np.uint8))
            continue
        low, high = np.percentile(valid, [2, 98])
        if high == low:
            high = valid.max()
        if high == low:
            normalised.append(np.zeros(band.shape, dtype=np.uint8))
            continue
        normalised.append(
            np.clip((band - low) / (high - low) * 255, 0, 255).astype(np.uint8)
        )

    Image.fromarray(np.stack(normalised, axis=-1)).save(png_path)


def build_dataset(detected_ships_dir: Path, dataset_dir: Path) -> Path:
    """
    Aggregate all per-image subdirs from detected_ships_dir into a single flat
    dataset directory and write dataset.yaml.

    GeoTIFFs are converted to normalised PNGs because Pillow (used by YOLO
    internally) cannot decode float32 multi-band GeoTIFFs.  Label .txt files
    are symlinked; their stems match the PNG stems so YOLO pairs them correctly.
    Stale ultralytics .cache files are removed so a fresh scan always runs.
    """
    images_out = dataset_dir / "images"
    labels_out = dataset_dir / "labels"
    images_out.mkdir(parents=True, exist_ok=True)
    labels_out.mkdir(parents=True, exist_ok=True)

    # Remove stale cache so ultralytics rescans cleanly
    for cache in dataset_dir.rglob("*.cache"):
        cache.unlink()

    found = 0
    for subdir in sorted(detected_ships_dir.iterdir()):
        if not subdir.is_dir():
            continue
        images_src = subdir / "images"
        labels_src = subdir / "labels"
        if not (images_src.exists() and labels_src.exists()):
            continue

        for img in images_src.iterdir():
            if img.suffix.lower() in TIFF_SUFFIXES:
                png_path = images_out / (img.stem + ".png")
                if not png_path.exists():
                    logger.info("Converting %s → %s", img.name, png_path.name)
                    _geotiff_to_png(img.resolve(), png_path)
            else:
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
        hsv_h=0.0,
        hsv_s=0.0,
        hsv_v=0.1,
        fliplr=0.5,
        flipud=0.5,
        degrees=45.0,
        patience=20,
    )
    best = runs_dir / "train" / "weights" / "best.pt"
    logger.info("Best weights saved to: %s", best)
    return best
