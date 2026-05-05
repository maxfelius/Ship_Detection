import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from src.ais_tracks.fetch_ais import _fetch_image
from src.cv2_detection.detect import _detect_image
from src.ship_matching.match_ships import _match_image

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
IMAGE_DIR = ROOT / "data/image"
AIS_DIR = ROOT / "data/ais"
CONFIG_PATH = AIS_DIR / "ais_config.yaml"


def main() -> None:
    load_dotenv(ROOT / ".env")
    client_id = os.environ["CLIENT_ID"]
    client_secret = os.environ["CLIENT_SECRET"]

    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files found in {IMAGE_DIR}")

    with open(CONFIG_PATH) as f:
        api = yaml.safe_load(f)["api"]

    cache_dir = AIS_DIR / "cache"

    for image_path in tiff_files:
        logger.info("─── %s ───", image_path.name)
        _detect_image(image_path)
        _fetch_image(image_path, api, client_id, client_secret, cache_dir)
        _match_image(image_path)
