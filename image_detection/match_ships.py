import logging
from pathlib import Path

from src.ship_matching.matcher import load_blobs, load_ais_points, match_blobs_to_ais
from src.ship_matching.export import save_results

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent
IMAGE_DIR = ROOT / "data/image"
DETECTIONS_DIR = ROOT / "data/cv2detections"
AIS_DIR = ROOT / "data/ais"
OUTPUT_DIR = ROOT / "data/detected_ships"

MAX_DISTANCE_M = 1000.0  # metres; raise to be more permissive, lower to be stricter


def main() -> None:
    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files in {IMAGE_DIR}")
    image_path = tiff_files[0]

    detection_files = sorted(DETECTIONS_DIR.glob("*.geojson"))
    if not detection_files:
        raise FileNotFoundError(f"No detections in {DETECTIONS_DIR} — run 'make detect' first.")

    ais_image_dir = AIS_DIR / image_path.stem
    ais_tracks = sorted(ais_image_dir.glob("*_track.geojson"))
    if not ais_tracks:
        raise FileNotFoundError(
            f"No AIS tracks in {ais_image_dir} — run 'make ais' first."
        )

    blobs = load_blobs(detection_files[0])
    logger.info("Blobs loaded: %d", len(blobs))

    ais_points = load_ais_points(ais_image_dir)
    logger.info("AIS points loaded: %d from %d tracks", len(ais_points), len(ais_tracks))

    matched = match_blobs_to_ais(blobs, ais_points, max_distance_m=MAX_DISTANCE_M)

    n_matched = sum(1 for b in matched if b["matched"])
    logger.info(
        "Matched: %d / %d blobs within %gm of an AIS position",
        n_matched, len(matched), MAX_DISTANCE_M,
    )
    for b in matched:
        status = f"SHIP  mmsi={b['mmsi']}  dist={b['nearest_distance_m']}m" if b["matched"] \
            else f"unmatched  nearest={b['nearest_distance_m']}m"
        logger.info("  [%s]  lon=%.5f lat=%.5f", status, b["lon"], b["lat"])

    geojson_path, label_path, dataset_path = save_results(matched, image_path, OUTPUT_DIR)
    logger.info("GeoJSON      → %s", geojson_path)
    logger.info("YOLO labels  → %s  (%d ships)", label_path, n_matched)
    logger.info("Dataset YAML → %s", dataset_path)


if __name__ == "__main__":
    main()
