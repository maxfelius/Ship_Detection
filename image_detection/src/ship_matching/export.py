import json
from pathlib import Path

import rasterio
import yaml


def to_geojson(matched_blobs: list[dict]) -> dict:
    """
    Build a GeoJSON FeatureCollection from matched/unmatched blobs.
    Each feature carries all detection and AIS match properties for QGIS styling.
    """
    features = []
    for blob in matched_blobs:
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [blob["lon"], blob["lat"]]},
                "properties": {
                    "label": "ship" if blob["matched"] else "unknown",
                    "matched": blob["matched"],
                    "mmsi": blob.get("mmsi"),
                    "ais_timestamp": blob.get("ais_timestamp"),
                    "nearest_distance_m": blob.get("nearest_distance_m"),
                    "area_px": blob.get("area_px"),
                    "bbox_x": blob.get("bbox_x"),
                    "bbox_y": blob.get("bbox_y"),
                    "bbox_w": blob.get("bbox_w"),
                    "bbox_h": blob.get("bbox_h"),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def to_yolo_lines(matched_blobs: list[dict], img_width: int, img_height: int) -> list[str]:
    """
    Produce YOLO label lines for AIS-confirmed ship detections only.
    Format: class cx cy w h  (all values normalised 0-1)
    class 0 = ship
    """
    lines = []
    for blob in matched_blobs:
        if not blob.get("matched"):
            continue
        cx = (blob["bbox_x"] + blob["bbox_w"] / 2) / img_width
        cy = (blob["bbox_y"] + blob["bbox_h"] / 2) / img_height
        w = blob["bbox_w"] / img_width
        h = blob["bbox_h"] / img_height
        lines.append(f"0 {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
    return lines


def save_results(
    matched_blobs: list[dict],
    image_path: Path,
    output_dir: Path,
) -> tuple[Path, Path, Path]:
    # Each image gets its own subdirectory under the shared output root
    image_dir = output_dir / image_path.stem
    images_dir = image_dir / "images"
    labels_dir = image_dir / "labels"
    image_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(exist_ok=True)
    labels_dir.mkdir(exist_ok=True)

    # GeoJSON for QGIS
    geojson_path = image_dir / "detected_ships.geojson"
    geojson_path.write_text(json.dumps(to_geojson(matched_blobs), indent=2))

    # YOLO labels
    with rasterio.open(image_path) as ds:
        img_w, img_h = ds.width, ds.height

    label_lines = to_yolo_lines(matched_blobs, img_w, img_h)
    label_path = labels_dir / (image_path.stem + ".txt")
    label_path.write_text("\n".join(label_lines) + ("\n" if label_lines else ""))

    # YOLO dataset config — image path is relative so it works from any location
    dataset_cfg = {
        "path": str(image_dir.resolve()),
        "train": "images",
        "val": "images",
        "nc": 1,
        "names": ["ship"],
    }
    dataset_path = image_dir / "dataset.yaml"
    dataset_path.write_text(yaml.dump(dataset_cfg, default_flow_style=False))

    # Symlink image into images/ so YOLO can find it alongside the label
    link_path = images_dir / image_path.name
    if not link_path.exists():
        link_path.symlink_to(image_path.resolve())

    return geojson_path, label_path, dataset_path
