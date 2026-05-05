import importlib
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

COMMANDS = {
    "all":    "src.pipeline",
    "detect": "src.cv2_detection.detect",
    "ais":    "src.ais_tracks.fetch_ais",
    "match":  "src.ship_matching.match_ships",
    "train":  "src.yolo_detection.train_yolo",
    "infer":  "src.yolo_detection.infer_yolo",
}

USAGE = (
    "usage: python main.py <command> [args]\n\n"
    "commands:\n"
    "  all             detect → ais → match for every image (skips already-processed)\n"
    "  detect          cv2 blob detection on data/image/\n"
    "  ais             fetch AIS tracks from Barentswatch\n"
    "  match           match blobs to AIS tracks\n"
    "  train           download base weights + fine-tune YOLO\n"
    "  infer           run trained YOLO model  (--image PATH [--model PATH] [--conf N])\n"
)


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(USAGE)
        sys.exit(0 if len(sys.argv) < 2 else 1)

    command = sys.argv[1]
    # Strip the subcommand so any argparse inside the module sees only its own flags.
    sys.argv = [sys.argv[0]] + sys.argv[2:]

    importlib.import_module(COMMANDS[command]).main()


if __name__ == "__main__":
    main()
