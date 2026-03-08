"""
Step 00 — Inventory

Scan the raw data folder, parse scene metadata from burst-level .SAFE filenames,
check file integrity, and produce a manifest JSON listing every processable scene.

Each .SAFE directory here represents ONE burst from ONE sub-swath × polarization.
We group bursts by (date + take_id) to form logical "scenes".
"""

import json
import sys
from pathlib import Path

import yaml

# Allow running as a script directly
PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json
from pipeline.utils.metadata import parse_safe_name, get_footprint_from_manifest

logger = get_logger("step_00")


def load_config(config_path: Path) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def bbox_intersects(footprint: list, roi: dict) -> bool:
    """Check if [min_lon, min_lat, max_lon, max_lat] intersects the ROI."""
    f_min_lon, f_min_lat, f_max_lon, f_max_lat = footprint
    return not (
        f_max_lon < roi["min_lon"]
        or f_min_lon > roi["max_lon"]
        or f_max_lat < roi["min_lat"]
        or f_min_lat > roi["max_lat"]
    )


def verify_safe_structure(safe_dir: Path) -> bool:
    """Check that the .SAFE directory has expected sub-components."""
    required = [
        safe_dir / "annotation",
        safe_dir / "measurement",
        safe_dir / "manifest.safe",
    ]
    return all(p.exists() for p in required)


def run(config: dict, scene_filter: str = None, force: bool = False) -> dict:
    """Run step 00: inventory scan."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    raw_dir = PROJ_ROOT / config["paths"]["raw_dir"]
    output_dir = processed_dir / "step_00_inventory"
    output_path = output_dir / "manifest.json"

    if output_path.exists() and not force:
        logger.info("Manifest already exists at %s, skipping (use --force to rerun)", output_path)
        with open(output_path) as f:
            return json.load(f)

    if not raw_dir.exists():
        logger.error("Raw data directory not found: %s", raw_dir)
        return []

    roi = config["roi"]
    safe_dirs = sorted(raw_dir.glob("*.SAFE"))
    logger.info("Found %d .SAFE directories in %s", len(safe_dirs), raw_dir)

    entries = []
    skipped = 0

    for safe_dir in safe_dirs:
        name = safe_dir.name
        meta = parse_safe_name(name)
        if meta is None:
            logger.warning("Unrecognised SAFE name format: %s", name)
            skipped += 1
            continue

        if scene_filter and meta["burst_id"] not in name and scene_filter not in name:
            continue

        if not verify_safe_structure(safe_dir):
            logger.warning("Incomplete SAFE structure: %s", name)
            skipped += 1
            continue

        manifest_path = safe_dir / "manifest.safe"
        footprint = get_footprint_from_manifest(manifest_path)
        if footprint is None:
            logger.warning("Could not parse footprint from manifest: %s", name)
            footprint = [-180, -90, 180, 90]  # default to all

        intersects = bbox_intersects(footprint, roi)

        entry = {
            "scene_id": safe_dir.stem,
            "safe_path": str(safe_dir.relative_to(PROJ_ROOT)),
            "mission": meta["mission"],
            "acquisition_datetime": meta["acquisition_datetime"],
            "burst_id": meta["burst_id"],
            "subswath": meta["subswath"],
            "polarization": meta["pol"],
            "take_id": meta["take"],
            "footprint_bbox": footprint,
            "intersects_roi": intersects,
            "status": "ready",
        }
        entries.append(entry)
        logger.debug(
            "  %s | subswath=%s pol=%s bbox=%.2f-%.2f lat=%.2f-%.2f intersects=%s",
            name,
            meta["subswath"],
            meta["pol"],
            footprint[0],
            footprint[2],
            footprint[1],
            footprint[3],
            intersects,
        )

    n_in_roi = sum(1 for e in entries if e["intersects_roi"])
    logger.info(
        "Inventory: %d entries (%d in ROI, %d skipped)",
        len(entries),
        n_in_roi,
        skipped,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(entries, output_path)
    logger.info("Manifest written to %s", output_path)
    return entries


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 00: Inventory scan")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    cfg = load_config(PROJ_ROOT / args.config)
    run(cfg, force=args.force)
