import json
import logging
from pathlib import Path

import rasterio
import numpy as np

from src.cv2_detection.cv2_blobdetection import detect_blobs
from src.cv2_detection.processing import normalize_to_uint8, blobs_to_geojson

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

IMAGE_DIR = Path(__file__).parent / "data/image"
OUTPUT_DIR = Path(__file__).parent / "data/cv2detections"

THRESHOLD = 100  # targets bright ship returns against dark ocean background
MIN_AREA_PX = 3  # minimum blob size in pixels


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

    img_uint8 = normalize_to_uint8(data)
    blobs = detect_blobs(img_uint8, threshold=THRESHOLD, min_area=MIN_AREA_PX)
    logger.info("Detections found: %d", len(blobs))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / (tiff_path.stem + "_detections.geojson")
    geojson = blobs_to_geojson(blobs, transform, crs)
    with open(out_path, "w") as f:
        json.dump(geojson, f, indent=2)

    logger.info("Saved: %s", out_path)


if __name__ == "__main__":
    main()
