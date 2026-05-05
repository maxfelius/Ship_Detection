import argparse
import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from src.ais_tracks.fetch_ais import _fetch_image
from src.ship_matching.matcher import load_ais_points, match_blobs_to_ais
from src.yolo_detection.detector import detections_to_geo_points, infer, save_inferred_results

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent.parent
RAW_DIR = ROOT / "data/inferred/raw"
PROCESSED_DIR = ROOT / "data/inferred/processed"
AIS_DIR = ROOT / "data/ais"
AIS_CONFIG_PATH = AIS_DIR / "ais_config.yaml"
DEFAULT_MODEL = ROOT / "data/model/runs/train/weights/best.pt"

MAX_DISTANCE_M = 1000.0


def _infer_image(
    image_path: Path,
    model_path: Path,
    conf: float,
    api: dict,
    client_id: str,
    client_secret: str,
    cache_dir: Path,
) -> None:
    out_path = PROCESSED_DIR / image_path.stem / "detections.geojson"
    if out_path.exists():
        logger.info("Skipping %s (already inferred)", image_path.name)
        return

    logger.info("─── %s ───", image_path.name)

    _fetch_image(image_path, api, client_id, client_secret, cache_dir)

    detections = infer(model_path, image_path, conf=conf)
    logger.info("%s — YOLO detections: %d", image_path.name, len(detections))

    geo_points = detections_to_geo_points(detections, image_path)

    ais_dir = AIS_DIR / image_path.stem
    ais_points = load_ais_points(ais_dir)
    logger.info("%s — AIS points available: %d", image_path.name, len(ais_points))

    matched = match_blobs_to_ais(geo_points, ais_points, max_distance_m=MAX_DISTANCE_M)
    n_matched = sum(1 for m in matched if m["matched"])
    logger.info(
        "%s — AIS-confirmed: %d / %d detections",
        image_path.name, n_matched, len(matched),
    )

    result_path = save_inferred_results(matched, image_path, PROCESSED_DIR)
    logger.info("Saved → %s", result_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="YOLO ship inference with AIS enrichment")
    parser.add_argument(
        "--model",
        default=str(DEFAULT_MODEL),
        help="Path to trained .pt weights (default: data/model/runs/train/weights/best.pt)",
    )
    parser.add_argument(
        "--conf", type=float, default=0.25, help="Confidence threshold 0–1 (default: 0.25)"
    )
    args = parser.parse_args()

    model_path = Path(args.model)
    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path} — run 'make train' first.")

    load_dotenv(ROOT / ".env")
    client_id = os.environ["CLIENT_ID"]
    client_secret = os.environ["CLIENT_SECRET"]

    tiff_files = sorted(RAW_DIR.glob("*.tiff")) + sorted(RAW_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files found in {RAW_DIR}")

    with open(AIS_CONFIG_PATH) as f:
        api = yaml.safe_load(f)["api"]

    cache_dir = AIS_DIR / "cache"

    for image_path in tiff_files:
        _infer_image(image_path, model_path, args.conf, api, client_id, client_secret, cache_dir)
