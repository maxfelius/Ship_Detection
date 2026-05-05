import json
import logging
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import xy

from src.cv2_blobdetection import detect_blobs

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

IMAGE_DIR = Path(__file__).parent / "data/image"
OUTPUT_DIR = Path(__file__).parent / "data/cv2detections"

THRESHOLD = 200  # high threshold targets bright ship returns against dark ocean
MIN_AREA_PX = 5  # minimum blob size in pixels


def _normalize_to_uint8(data: np.ndarray) -> np.ndarray:
    """
    Stretch the 2nd–98th percentile of *valid* (non-zero, non-nan) pixels to 0–255.
    Zero/nan pixels stay 0 so they don't inflate the percentile baseline.
    """
    valid = data[(data != 0) & np.isfinite(data)]
    if valid.size == 0:
        return np.zeros_like(data, dtype=np.uint8)
    low, high = np.percentile(valid, [2, 98])
    if high == low:
        high = valid.max()
    if high == low:
        return np.zeros_like(data, dtype=np.uint8)
    stretched = np.clip((data - low) / (high - low) * 255, 0, 255)
    return stretched.astype(np.uint8)


def _blobs_to_geojson(blobs: list[dict], transform, crs) -> dict:
    features = []
    for blob in blobs:
        # centroid_x is column (pixel x), centroid_y is row (pixel y)
        lon, lat = xy(transform, blob["centroid_y"], blob["centroid_x"])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "area_px": blob["area"],
                    "bbox_x": blob["x"],
                    "bbox_y": blob["y"],
                    "bbox_w": blob["w"],
                    "bbox_h": blob["h"],
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "name": "cv2_detections",
        "crs": {"type": "name", "properties": {"name": str(crs)}},
        "features": features,
    }


def main() -> None:
    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files found in {IMAGE_DIR}")

    tiff_path = tiff_files[0]
    logger.info("Processing: %s", tiff_path.name)

    with rasterio.open(tiff_path) as ds:
        data = ds.read(1).astype(np.float32)
        transform = ds.transform
        crs = ds.crs
        nodata = ds.nodata

    if nodata is not None:
        data[data == nodata] = np.nan

    img_uint8 = _normalize_to_uint8(data)
    blobs = detect_blobs(img_uint8, threshold=THRESHOLD, min_area=MIN_AREA_PX)
    logger.info("Detections found: %d", len(blobs))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / (tiff_path.stem + "_detections.geojson")
    geojson = _blobs_to_geojson(blobs, transform, crs)
    with open(out_path, "w") as f:
        json.dump(geojson, f, indent=2)

    logger.info("Saved: %s", out_path)


if __name__ == "__main__":
    main()
