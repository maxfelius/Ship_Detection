"""
Step 09 — Convert to dB (Final Output)

Convert linear sigma0 intensity to decibels: 10 × log10(sigma0).
Clip to a sensible range and write the final analysis-ready GeoTIFF.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.transform import from_bounds

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_09")


def linear_to_db(sigma0: np.ndarray, nodata: float = -9999.0) -> np.ndarray:
    """
    Convert linear sigma0 to dB: 10 * log10(sigma0).
    Where sigma0 <= 0 or NaN → nodata.
    """
    sigma0_db = np.full_like(sigma0, nodata, dtype=np.float32)
    valid = np.isfinite(sigma0) & (sigma0 > 0)
    sigma0_db[valid] = (10.0 * np.log10(sigma0[valid].astype(np.float64))).astype(np.float32)
    return sigma0_db


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 09: convert to dB."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    geo_dir = processed_dir / "step_08_terrain_correction"
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_09_final"

    clip_min = config.get("db_conversion", {}).get("clip_min_db", -30.0)
    clip_max = config.get("db_conversion", {}).get("clip_max_db", 0.0)
    nodata = config.get("db_conversion", {}).get("nodata", -9999.0)

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info(
        "Converting %d bursts to dB (clip=[%.1f, %.1f] dB)",
        len(sel_files), clip_min, clip_max
    )
    results = []
    log_entries = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_tif = output_dir / f"{scene_id}_{subswath}_sigma0_dB.tif"

        if output_tif.exists() and not force:
            logger.debug("Already exists: %s", output_tif)
            results.append(str(output_tif.relative_to(PROJ_ROOT)))
            continue

        geo_tif = geo_dir / scene_id / f"{scene_id}_{subswath}_sigma0_geocoded.tif"
        if not geo_tif.exists():
            logger.error("Geocoded TIF not found: %s", geo_tif)
            continue

        try:
            with rasterio.open(geo_tif) as src:
                sigma0 = src.read(1).astype(np.float32)
                transform = src.transform
                crs = src.crs
                height, width = src.height, src.width
                bounds = src.bounds
                tags = dict(src.tags())

            # Convert to dB
            sigma0_db = linear_to_db(sigma0, nodata=nodata)

            # Clip to [clip_min, clip_max] where data is valid
            valid_db = sigma0_db != nodata
            sigma0_db[valid_db] = np.clip(sigma0_db[valid_db], clip_min, clip_max)

            n_valid = int(valid_db.sum())
            n_total = sigma0_db.size
            logger.info(
                "%s %s %s: dB range=[%.2f, %.2f], valid=%.1f%%",
                scene_id, subswath, pol,
                float(sigma0_db[valid_db].min()) if n_valid > 0 else float("nan"),
                float(sigma0_db[valid_db].max()) if n_valid > 0 else float("nan"),
                100.0 * n_valid / n_total
            )

            # Write final GeoTIFF
            output_dir.mkdir(parents=True, exist_ok=True)
            with rasterio.open(
                output_tif,
                "w",
                driver="GTiff",
                height=height,
                width=width,
                count=1,
                dtype=np.float32,
                crs=crs,
                transform=transform,
                compress="LZW",
                nodata=nodata,
            ) as dst:
                dst.write(sigma0_db, 1)
                out_tags = {
                    "scene_id": scene_id,
                    "subswath": subswath,
                    "polarization": pol,
                    "acquisition_datetime": entry.get("acquisition_datetime", ""),
                    "db_clip_min": str(clip_min),
                    "db_clip_max": str(clip_max),
                    "pipeline_step": "09_to_db",
                    "pipeline_version": "0.1.0",
                    "processing_date": datetime.utcnow().isoformat() + "Z",
                }
                out_tags.update(tags)
                dst.update_tags(**out_tags)

            logger.info("Saved final dB GeoTIFF: %s", output_tif)
            results.append(str(output_tif.relative_to(PROJ_ROOT)))

            log_entries.append({
                "scene_id": scene_id,
                "subswath": subswath,
                "polarization": pol,
                "output": str(output_tif.relative_to(PROJ_ROOT)),
                "bounds": [bounds.left, bounds.bottom, bounds.right, bounds.top],
                "shape": [height, width],
                "n_valid_pixels": n_valid,
                "db_range": [
                    float(sigma0_db[valid_db].min()) if n_valid > 0 else None,
                    float(sigma0_db[valid_db].max()) if n_valid > 0 else None,
                ],
                "status": "ok",
                "timestamp": datetime.utcnow().isoformat() + "Z",
            })

        except Exception as e:
            logger.error("Failed dB conversion for %s: %s", scene_id, e)
            log_entries.append({
                "scene_id": scene_id,
                "status": "error",
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat() + "Z",
            })

    # Write processing log
    if log_entries:
        # Use the first scene_id for the log filename
        first_scene = sel_files[0].stem.replace("_burst_selection", "") if sel_files else "unknown"
        if scene_filter:
            log_name = f"processing_log_{scene_filter}.json"
        else:
            log_name = "processing_log.json"
        output_dir.mkdir(parents=True, exist_ok=True)
        save_json(log_entries, output_dir / log_name)

    logger.info("dB conversion complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 09: Convert to dB")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
