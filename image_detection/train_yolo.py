import logging
from pathlib import Path

from src.yolo_detection.downloader import ensure_base_model
from src.yolo_detection.trainer import build_dataset, train

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent
MODEL_DIR = ROOT / "data/model"
DETECTED_SHIPS_DIR = ROOT / "data/detected_ships"


def main() -> None:
    base_model = ensure_base_model(MODEL_DIR)
    logger.info("Base model: %s", base_model)

    dataset_yaml = build_dataset(DETECTED_SHIPS_DIR, MODEL_DIR / "dataset")

    best_weights = train(
        base_model_path=base_model,
        dataset_yaml=dataset_yaml,
        runs_dir=MODEL_DIR / "runs",
    )
    logger.info("Training complete → %s", best_weights)


if __name__ == "__main__":
    main()
