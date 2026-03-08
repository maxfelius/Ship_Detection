"""
Step 10 — Mosaic Inventory

Scan all GeoTIFFs in step_09_final/, parse scene metadata from filenames,
read each file's spatial extent and validity, and group them into mosaic
batches according to the configured grouping.strategy.

Input:  data/processed/step_09_final/*_sigma0_dB.tif
Output: data/processed/step_10_mosaic_inventory/mosaic_inventory.json
        data/processed/step_10_mosaic_inventory/scene_footprints.geojson
"""

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json

logger = get_logger("step_10")

STEP_DIR = "step_10_mosaic_inventory"

# Pattern: S1C_SLC_20260307T060504_015782_IW1_VV_055012_IW1_sigma0_dB.tif
_DATE_RE = re.compile(r"S1[ABC]_SLC_(\d{8})T(\d{6})")


def _parse_filename(tif_path: Path) -> dict | None:
    """Extract metadata from a step_09 GeoTIFF filename."""
    name = tif_path.name
    m = _DATE_RE.search(name)
    if not m:
        logger.warning("Cannot parse date from filename: %s", name)
        return None

    date_str = m.group(1)   # e.g. "20260307"
    time_str = m.group(2)   # e.g. "060504"

    # Subswath: look for IW[123]
    sw_match = re.findall(r"(IW[123])", name)
    subswath = sw_match[0] if sw_match else "IW?"

    # Polarization
    pol_match = re.search(r"_(VV|VH|HH|HV)_", name)
    polarization = pol_match.group(1) if pol_match else "?"

    # scene_id: everything before _sigma0_dB.tif
    stem = tif_path.stem
    if stem.endswith("_sigma0_dB"):
        scene_id = stem[: -len("_sigma0_dB")]
    else:
        scene_id = stem

    acq_dt = (
        f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
        f"T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}Z"
    )

    return {
        "scene_id": scene_id,
        "subswath": subswath,
        "polarization": polarization,
        "date": date_str,
        "acquisition_datetime": acq_dt,
    }


def _read_file_meta(tif_path: Path, nodata: float = -9999.0) -> dict:
    """Open a GeoTIFF and return spatial metadata + valid fraction."""
    with rasterio.open(tif_path) as ds:
        bounds = ds.bounds
        n_bands = ds.count
        file_nodata = ds.nodata if ds.nodata is not None else nodata
        data = ds.read(1)
        valid_mask = data != file_nodata
        valid_frac = float(valid_mask.mean())

        tags = ds.tags()
        pol = tags.get("polarization", "VV")
        bands = [f"{pol}_dB"] if n_bands == 1 else [f"band_{i}" for i in range(1, n_bands + 1)]

    return {
        "bounds": [
            float(bounds.left),
            float(bounds.bottom),
            float(bounds.right),
            float(bounds.top),
        ],
        "valid_frac": round(valid_frac, 4),
        "bands": bands,
    }


def _group_by_strategy(scenes: list, strategy: str) -> dict:
    """Group scene dicts into mosaic groups. Returns {mosaic_id: [scene, ...]}."""
    groups: dict[str, list] = {}

    for scene in scenes:
        date = scene["date"]
        acq_dt = datetime.fromisoformat(scene["acquisition_datetime"].replace("Z", "+00:00"))

        if strategy == "daily":
            key = f"mosaic_{date}"
        elif strategy == "weekly":
            iso_year, iso_week, _ = acq_dt.isocalendar()
            key = f"mosaic_{iso_year}W{iso_week:02d}"
        elif strategy == "monthly":
            key = f"mosaic_{date[:6]}"
        elif strategy == "orbit_pass":
            orbit_match = re.search(r"_(\d{5,6})_IW", scene["scene_id"])
            orbit = orbit_match.group(1) if orbit_match else "000000"
            key = f"mosaic_orbit_{orbit}"
        else:
            key = f"mosaic_{date}"

        groups.setdefault(key, []).append(scene)

    return groups


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Scan step_09_final GeoTIFFs and build mosaic inventory.

    Input:  data/processed/step_09_final/
    Output: data/processed/step_10_mosaic_inventory/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load mosaic config
    mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
    with open(mosaic_config_path) as f:
        mcfg = yaml.safe_load(f)

    step09_dir = proj_root / mcfg["paths"]["step09_dir"]

    inventory_path = out_dir / "mosaic_inventory.json"
    footprint_path = out_dir / "scene_footprints.geojson"

    if inventory_path.exists() and footprint_path.exists() and not force:
        logger.info("Inventory already exists — skipping (use --force to rerun)")
        return [str(inventory_path), str(footprint_path)]

    strategy = mcfg.get("grouping", {}).get("strategy", "daily")
    nodata = mcfg.get("output", {}).get("nodata", -9999.0)

    # Glob all sigma0_dB TIFFs
    tifs = sorted(step09_dir.glob("*_sigma0_dB.tif"))
    logger.info("Found %d GeoTIFF(s) in %s", len(tifs), step09_dir)

    if scene_filter:
        tifs = [t for t in tifs if scene_filter in t.name]
        logger.info("After scene_filter=%r: %d file(s)", scene_filter, len(tifs))

    if not tifs:
        logger.warning("No *_sigma0_dB.tif files found in %s", step09_dir)
        save_json(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "grouping_strategy": strategy,
                "mosaic_groups": [],
            },
            inventory_path,
        )
        footprint_path.write_text('{"type":"FeatureCollection","features":[]}')
        return [str(inventory_path)]

    # Parse and read metadata for each file
    scenes = []
    for tif_path in tifs:
        meta = _parse_filename(tif_path)
        if meta is None:
            continue

        logger.debug("Reading %s ...", tif_path.name)
        try:
            file_meta = _read_file_meta(tif_path, nodata=nodata)
        except Exception as e:
            logger.warning("Cannot read %s: %s", tif_path.name, e)
            continue

        if file_meta["valid_frac"] < 0.01:
            logger.warning(
                "Skipping %s — valid_frac=%.3f (< 1%%, effectively empty)",
                tif_path.name, file_meta["valid_frac"],
            )
            continue

        scene = {
            "tif_path": str(tif_path.relative_to(proj_root)),
            **meta,
            **file_meta,
        }
        scenes.append(scene)
        logger.info(
            "  %s | bounds=%s | valid=%.1f%%",
            tif_path.name,
            [round(b, 4) for b in file_meta["bounds"]],
            100 * file_meta["valid_frac"],
        )

    # Group by strategy
    groups = _group_by_strategy(scenes, strategy)
    logger.info(
        "Grouped %d scene(s) into %d mosaic group(s) (strategy=%s)",
        len(scenes), len(groups), strategy,
    )

    mosaic_groups = []
    geojson_features = []

    for mosaic_id, group_scenes in sorted(groups.items()):
        all_bounds = [s["bounds"] for s in group_scenes]
        combined = [
            min(b[0] for b in all_bounds),
            min(b[1] for b in all_bounds),
            max(b[2] for b in all_bounds),
            max(b[3] for b in all_bounds),
        ]
        date_val = group_scenes[0]["date"]
        date_fmt = f"{date_val[:4]}-{date_val[4:6]}-{date_val[6:8]}"

        mosaic_groups.append(
            {
                "mosaic_id": mosaic_id,
                "date": date_fmt,
                "scenes": group_scenes,
                "combined_bounds": combined,
                "total_scenes": len(group_scenes),
            }
        )

        # GeoJSON feature per scene
        for s in group_scenes:
            b = s["bounds"]
            geojson_features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "scene_id": s["scene_id"],
                        "mosaic_id": mosaic_id,
                        "acquisition_datetime": s["acquisition_datetime"],
                        "valid_frac": s["valid_frac"],
                        "subswath": s["subswath"],
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [b[0], b[1]],
                                [b[2], b[1]],
                                [b[2], b[3]],
                                [b[0], b[3]],
                                [b[0], b[1]],
                            ]
                        ],
                    },
                }
            )

        logger.info(
            "  %s: %d scene(s), combined_bounds=%s",
            mosaic_id, len(group_scenes), [round(c, 4) for c in combined],
        )

    # Write outputs
    inventory = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "grouping_strategy": strategy,
        "mosaic_groups": mosaic_groups,
    }
    save_json(inventory, inventory_path)
    logger.info("Saved inventory: %s", inventory_path)

    geojson = {
        "type": "FeatureCollection",
        "features": geojson_features,
    }
    with open(footprint_path, "w") as f:
        json.dump(geojson, f, indent=2)
    logger.info("Saved footprints GeoJSON: %s", footprint_path)

    return [str(inventory_path), str(footprint_path)]
