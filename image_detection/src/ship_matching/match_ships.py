import logging
from pathlib import Path

from src.ship_matching.export import save_results
from src.ship_matching.matcher import load_ais_points, load_blobs, match_blobs_to_ais

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent.parent
IMAGE_DIR = ROOT / "data/image"
DETECTIONS_DIR = ROOT / "data/cv2detections"
AIS_DIR = ROOT / "data/ais"
OUTPUT_DIR = ROOT / "data/detected_ships"

MAX_DISTANCE_M = 1000.0  # metres; raise to be more permissive, lower to be stricter


def _match_image(image_path: Path) -> None:
    out_path = OUTPUT_DIR / image_path.stem / "detected_ships.geojson"
    if out_path.exists():
        logger.info("Skipping %s (already matched)", image_path.name)
        return

    detection_file = DETECTIONS_DIR / (image_path.stem + "_detections.geojson")
    if not detection_file.exists():
        logger.warning("No detections for %s — run 'make detect' first.", image_path.name)
        return

    ais_image_dir = AIS_DIR / image_path.stem
    ais_tracks = sorted(ais_image_dir.glob("*_track.geojson"))
    if not ais_tracks:
        logger.warning("No AIS tracks for %s — run 'make ais' first.", image_path.name)
        return

    blobs = load_blobs(detection_file)
    logger.info("%s — blobs: %d", image_path.name, len(blobs))

    ais_points = load_ais_points(ais_image_dir)
    logger.info("%s — AIS points: %d from %d tracks", image_path.name, len(ais_points), len(ais_tracks))

    matched = match_blobs_to_ais(blobs, ais_points, max_distance_m=MAX_DISTANCE_M)

    n_matched = sum(1 for b in matched if b["matched"])
    logger.info(
        "%s — matched: %d / %d blobs within %gm",
        image_path.name, n_matched, len(matched), MAX_DISTANCE_M,
    )
    for b in matched:
        status = f"SHIP  mmsi={b['mmsi']}  dist={b['nearest_distance_m']}m" if b["matched"] \
            else f"unmatched  nearest={b['nearest_distance_m']}m"
        logger.info("  [%s]  lon=%.5f lat=%.5f", status, b["lon"], b["lat"])

    geojson_path, label_path, dataset_path = save_results(matched, image_path, OUTPUT_DIR)
    logger.info("GeoJSON      → %s", geojson_path)
    logger.info("YOLO labels  → %s  (%d ships)", label_path, n_matched)
    logger.info("Dataset YAML → %s", dataset_path)


def main() -> None:
    tiff_files = sorted(IMAGE_DIR.glob("*.tiff")) + sorted(IMAGE_DIR.glob("*.tif"))
    if not tiff_files:
        raise FileNotFoundError(f"No TIFF files in {IMAGE_DIR}")

    for image_path in tiff_files:
        _match_image(image_path)
