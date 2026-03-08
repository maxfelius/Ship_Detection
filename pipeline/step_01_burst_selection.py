"""
Step 01 — Burst Selection

For each scene (burst-level .SAFE) in the manifest that intersects the ROI,
verify the burst covers the ROI using GCPs from the annotation XML.

Since each .SAFE here is already a single burst/subswath/polarization,
the "selection" JSON records which .SAFE files are selected for processing.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json
from pipeline.utils.metadata import get_annotation_xml

logger = get_logger("step_01")


def parse_gcps(annotation_xml: Path) -> list:
    """Parse geolocationGridPoint elements from annotation XML."""
    tree = ET.parse(annotation_xml)
    root = tree.getroot()
    gcps = []
    for gp in root.findall(".//geolocationGridPoint"):
        gcps.append({
            "line": float(gp.findtext("line", 0)),
            "pixel": float(gp.findtext("pixel", 0)),
            "lat": float(gp.findtext("latitude", 0)),
            "lon": float(gp.findtext("longitude", 0)),
        })
    return gcps


def get_burst_bbox(gcps: list) -> tuple:
    """Get bounding box of a burst from its GCPs."""
    lats = [g["lat"] for g in gcps]
    lons = [g["lon"] for g in gcps]
    return min(lons), min(lats), max(lons), max(lats)


def bbox_intersects(burst_bbox: tuple, roi: dict) -> bool:
    """Check if burst bounding box intersects the ROI."""
    b_min_lon, b_min_lat, b_max_lon, b_max_lat = burst_bbox
    return not (
        b_max_lon < roi["min_lon"]
        or b_min_lon > roi["max_lon"]
        or b_max_lat < roi["min_lat"]
        or b_min_lat > roi["max_lat"]
    )


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 01: burst selection."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    output_dir = processed_dir / "step_01_burst_selection"
    manifest_path = processed_dir / "step_00_inventory" / "manifest.json"

    if not manifest_path.exists():
        logger.error("Manifest not found: %s — run step 00 first", manifest_path)
        return []

    manifest = load_json(manifest_path)
    roi = config["roi"]
    configured_subswaths = config["sar"]["subswaths"]
    configured_pols = config["sar"]["polarizations"]

    # Filter manifest entries
    if scene_filter:
        # When scene filter is provided, use it as primary filter (ignore ROI for explicit requests)
        candidates = [e for e in manifest if scene_filter in e["scene_id"]]
        if not candidates:
            # Fallback: filter by intersects_roi only
            candidates = [e for e in manifest if e["intersects_roi"]]
    else:
        candidates = [e for e in manifest if e["intersects_roi"]]

    logger.info(
        "Processing %d candidate entries (ROI-intersecting) from manifest",
        len(candidates),
    )

    selected = []

    for entry in candidates:
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        # Filter by configured subswaths/polarizations
        if subswath not in configured_subswaths:
            logger.debug("Skipping %s (subswath %s not in config)", scene_id, subswath)
            continue
        if pol not in configured_pols:
            logger.debug("Skipping %s (pol %s not in config)", scene_id, pol)
            continue

        output_path = output_dir / f"{scene_id}_burst_selection.json"
        if output_path.exists() and not force:
            logger.debug("Already exists: %s", output_path)
            existing = load_json(output_path)
            selected.append(existing)
            continue

        safe_dir = PROJ_ROOT / entry["safe_path"]
        ann_xml = get_annotation_xml(safe_dir)
        if ann_xml is None:
            logger.warning("No annotation XML found for %s", scene_id)
            continue

        try:
            gcps = parse_gcps(ann_xml)
        except Exception as e:
            logger.error("Failed to parse GCPs for %s: %s", scene_id, e)
            continue

        if not gcps:
            logger.warning("No GCPs found for %s", scene_id)
            continue

        burst_bbox = get_burst_bbox(gcps)
        in_roi = bbox_intersects(burst_bbox, roi)

        logger.info(
            "%s | %s %s | bbox=%.3f-%.3f lat=%.3f-%.3f | in_roi=%s",
            scene_id, subswath, pol,
            burst_bbox[0], burst_bbox[2], burst_bbox[1], burst_bbox[3],
            in_roi,
        )

        if not in_roi:
            logger.info("  -> Burst does not intersect ROI, skipping")
            continue

        result = {
            "scene_id": scene_id,
            "safe_path": entry["safe_path"],
            "acquisition_datetime": entry["acquisition_datetime"],
            "burst_id": entry["burst_id"],
            "subswath": subswath,
            "polarization": pol,
            "burst_bbox": list(burst_bbox),
            "in_roi": True,
            "gcp_count": len(gcps),
        }

        output_dir.mkdir(parents=True, exist_ok=True)
        save_json(result, output_path)
        selected.append(result)

    logger.info("Burst selection complete: %d bursts selected", len(selected))
    return selected


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 01: Burst selection")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
