import json
import logging
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import xy
from ultralytics import YOLO

logger = logging.getLogger(__name__)


def _to_uint8_png(image_path: Path, png_path: Path) -> None:
    """Normalise a float32 GeoTIFF to uint8 PNG using the same method as training."""
    with rasterio.open(image_path) as ds:
        n = min(ds.count, 3)
        raw = [ds.read(i + 1).astype(np.float32) for i in range(n)]

    if len(raw) == 1:
        raw = raw * 3

    bands = []
    for band in raw:
        valid = band[(band != 0) & np.isfinite(band)]
        if valid.size == 0:
            bands.append(np.zeros(band.shape, dtype=np.uint8))
            continue
        low, high = np.percentile(valid, [2, 98])
        if high == low:
            high = valid.max()
        if high == low:
            bands.append(np.zeros(band.shape, dtype=np.uint8))
            continue
        bands.append(np.clip((band - low) / (high - low) * 255, 0, 255).astype(np.uint8))

    Image.fromarray(np.stack(bands, axis=-1)).save(png_path)


def infer(model_path: Path, image_path: Path, conf: float = 0.25) -> list[dict]:
    """Run YOLO inference on a GeoTIFF and return detections in pixel coordinates."""
    model = YOLO(str(model_path))

    with tempfile.TemporaryDirectory() as tmp:
        png_path = Path(tmp) / (image_path.stem + ".png")
        _to_uint8_png(image_path, png_path)
        results = model(str(png_path), conf=conf, verbose=False)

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


def detections_to_geo_points(detections: list[dict], image_path: Path) -> list[dict]:
    """Project pixel-coordinate detections to WGS84 lon/lat for AIS matching."""
    with rasterio.open(image_path) as ds:
        transform = ds.transform
    points = []
    for det in detections:
        cx_px = det["bbox_x"] + det["bbox_w"] / 2
        cy_px = det["bbox_y"] + det["bbox_h"] / 2
        lon, lat = xy(transform, cy_px, cx_px)
        points.append({"lon": lon, "lat": lat, **det})
    return points


def save_inferred_results(matched: list[dict], image_path: Path, output_dir: Path) -> Path:
    """Save AIS-enriched YOLO detections as GeoJSON in output_dir/{image_stem}/."""
    image_dir = output_dir / image_path.stem
    image_dir.mkdir(parents=True, exist_ok=True)

    features = []
    for det in matched:
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [det["lon"], det["lat"]]},
                "properties": {
                    "label": "ship" if det["matched"] else "unconfirmed",
                    "confidence": det.get("confidence"),
                    "matched": det["matched"],
                    "mmsi": det.get("mmsi"),
                    "ais_timestamp": det.get("ais_timestamp"),
                    "nearest_distance_m": det.get("nearest_distance_m"),
                    "bbox_x": det.get("bbox_x"),
                    "bbox_y": det.get("bbox_y"),
                    "bbox_w": det.get("bbox_w"),
                    "bbox_h": det.get("bbox_h"),
                },
            }
        )

    out_path = image_dir / "detections.geojson"
    out_path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, indent=2)
    )
    return out_path
