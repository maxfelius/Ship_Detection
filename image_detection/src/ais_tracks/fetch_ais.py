import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from src.ais_tracks.auth import get_token
from src.ais_tracks.client import get_mmsi_in_area, get_track
from src.ais_tracks.export import save_track
from src.ais_tracks.image_meta import extract_dates, extract_polygon

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent.parent
IMAGE_DIR = ROOT / "data/image"
AIS_DIR = ROOT / "data/ais"
CONFIG_PATH = AIS_DIR / "ais_config.yaml"


def _fetch_image(image_path: Path, api: dict, client_id: str, client_secret: str, cache_dir: Path) -> None:
    output_dir = AIS_DIR / image_path.stem
    if list(output_dir.glob("*_track.geojson")):
        logger.info("Skipping %s (AIS already fetched)", image_path.name)
        return

    from_date, to_date = extract_dates(image_path)
    polygon = extract_polygon(image_path)
    logger.info("Image:     %s", image_path.name)
    logger.info("from_date: %s", from_date)
    logger.info("to_date:   %s", to_date)
    logger.info("polygon:   bounds %s", polygon["coordinates"][0])

    output_dir.mkdir(parents=True, exist_ok=True)

    per_image_cfg = {
        "api": api,
        "query": {
            "from_date": from_date,
            "to_date": to_date,
            "polygon": polygon,
        },
    }
    with open(output_dir / "ais_config.yaml", "w") as f:
        yaml.dump(per_image_cfg, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
    logger.info("Wrote per-image config to %s", output_dir / "ais_config.yaml")

    token = get_token(client_id, client_secret, api["scope"], api["token_url"], cache_dir)
    logger.info("Token acquired")

    mmsi_list = get_mmsi_in_area(
        token, from_date, to_date, polygon,
        api["mmsi_in_area_url"], cache_dir,
    )
    logger.info("Vessels in area: %d  %s", len(mmsi_list), mmsi_list)

    for mmsi in mmsi_list:
        points = get_track(
            token, mmsi, from_date, to_date,
            api["tracks_url"], cache_dir,
        )
        out_path = save_track(mmsi, points, output_dir)
        logger.info("Saved  %-12s  %s  (%d points)", mmsi, out_path.name, len(points))


def main() -> None:
    load_dotenv(ROOT / ".env")
    client_id = os.environ["CLIENT_ID"]
    client_secret = os.environ["CLIENT_SECRET"]

    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files in {IMAGE_DIR}")

    with open(CONFIG_PATH) as f:
        api = yaml.safe_load(f)["api"]

    cache_dir = AIS_DIR / "cache"
    for image_path in tiff_files:
        _fetch_image(image_path, api, client_id, client_secret, cache_dir)
