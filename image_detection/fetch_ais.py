import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.ais_tracks.auth import get_token
from src.ais_tracks.client import get_mmsi_in_area, get_track
from src.ais_tracks.export import save_track

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent
IMAGE_DIR = ROOT / "data/image"
AIS_DIR = ROOT / "data/ais"
CONFIG_PATH = AIS_DIR / "ais_config.yaml"


def main() -> None:
    load_dotenv(ROOT / ".env")
    client_id = os.environ["CLIENT_ID"]
    client_secret = os.environ["CLIENT_SECRET"]

    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files in {IMAGE_DIR}")
    image_stem = tiff_files[0].stem

    with open(CONFIG_PATH) as f:
        cfg = yaml.safe_load(f)

    api = cfg["api"]
    query = cfg["query"]
    output_dir = AIS_DIR / image_stem   # per-image subfolder
    cache_dir = AIS_DIR / "cache"       # shared across images

    token = get_token(client_id, client_secret, api["scope"], api["token_url"], cache_dir)
    logger.info("Token acquired")

    mmsi_list = get_mmsi_in_area(
        token,
        query["from_date"],
        query["to_date"],
        query["polygon"],
        api["mmsi_in_area_url"],
        cache_dir,
    )
    logger.info("Vessels in area: %d  %s", len(mmsi_list), mmsi_list)

    for mmsi in mmsi_list:
        points = get_track(
            token,
            mmsi,
            query["from_date"],
            query["to_date"],
            api["tracks_url"],
            cache_dir,
        )
        out_path = save_track(mmsi, points, output_dir)
        logger.info("Saved  %-12s  %s  (%d points)", mmsi, out_path.name, len(points))


if __name__ == "__main__":
    main()
