import json
import logging
from pathlib import Path

import rasterio
from rasterio.transform import xy
from ultralytics import YOLO

logger = logging.getLogger(__name__)


def infer(model_path: Path, image_path: Path, conf: float = 0.25) -> list[dict]:
    """Run YOLO inference and return detections in pixel coordinates."""
    model = YOLO(str(model_path))
    results = model(str(image_path), conf=conf, verbose=False)

    detections = []
    for r in results:
        if r.boxes is None:
            continue
        for box in r.boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            detections.append(
                {
                    "bbox_x": int(x1),
                    "bbox_y": int(y1),
                    "bbox_w": int(x2 - x1),
                    "bbox_h": int(y2 - y1),
                    "confidence": round(float(box.conf[0]), 4),
                }
            )
    return detections


def _detections_to_geojson(detections: list[dict], image_path: Path) -> dict:
    with rasterio.open(image_path) as ds:
        transform = ds.transform
        crs = ds.crs

    features = []
    for det in detections:
        cx_px = det["bbox_x"] + det["bbox_w"] / 2
        cy_px = det["bbox_y"] + det["bbox_h"] / 2
        lon, lat = xy(transform, cy_px, cx_px)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "label": "ship",
                    "confidence": det["confidence"],
                    "bbox_x": det["bbox_x"],
                    "bbox_y": det["bbox_y"],
                    "bbox_w": det["bbox_w"],
                    "bbox_h": det["bbox_h"],
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": str(crs)}},
        "features": features,
    }


def save_geojson(detections: list[dict], image_path: Path, output_dir: Path) -> Path:
    """Save detections as a GeoJSON in a per-image subfolder of output_dir."""
    image_dir = output_dir / image_path.stem
    image_dir.mkdir(parents=True, exist_ok=True)
    out_path = image_dir / (image_path.stem + "_yolo_detections.geojson")
    out_path.write_text(json.dumps(_detections_to_geojson(detections, image_path), indent=2))
    return out_path
