import argparse
import logging
from pathlib import Path

from src.yolo_detection.detector import infer, save_geojson

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent
DEFAULT_MODEL = ROOT / "data/model/runs/train/weights/best.pt"
OUTPUT_DIR = ROOT / "data/detected_ships"


def main() -> None:
    parser = argparse.ArgumentParser(description="YOLO ship detection on a GeoTIFF")
    parser.add_argument("--image", required=True, help="Path to input GeoTIFF")
    parser.add_argument(
        "--model",
        default=str(DEFAULT_MODEL),
        help="Path to trained .pt weights (default: data/model/runs/train/weights/best.pt)",
    )
    parser.add_argument(
        "--conf", type=float, default=0.25, help="Confidence threshold 0–1 (default: 0.25)"
    )
    args = parser.parse_args()

    image_path = Path(args.image)
    model_path = Path(args.model)

    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")
    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path} — run 'make train' first.")

    detections = infer(model_path, image_path, conf=args.conf)
    logger.info("Detections: %d", len(detections))
    for d in detections:
        logger.info("  conf=%.3f  bbox=(%d,%d,%d,%d)", d["confidence"],
                    d["bbox_x"], d["bbox_y"], d["bbox_w"], d["bbox_h"])

    out_path = save_geojson(detections, image_path, OUTPUT_DIR)
    logger.info("Saved → %s", out_path)


if __name__ == "__main__":
    main()
