"""
Step 15 — Tile (Chip Mosaic → ML Tiles)

Slide a window across the mosaic to produce 640×640 chip GeoTIFFs suitable
for YOLO / ML training. Skips chips with too few valid or sea pixels.

Input:  data/processed/step_13_mosaic/{mosaic_id}_mosaic.tif
        data/processed/step_14_qa/{mosaic_id}_qa_report.json
        data/processed/step_14_qa/{mosaic_id}_gap_mask.tif  (optional, for sea_frac)
Output: data/processed/step_15_tiles/{mosaic_id}/images/*.tif
        data/processed/step_15_tiles/{mosaic_id}/labels/*.txt
        data/processed/step_15_tiles/{mosaic_id}/chips_index.csv
        data/processed/step_15_tiles/{mosaic_id}/tiling_meta.json
"""

import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import rasterio.windows
import yaml
from rasterio.transform import Affine

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_15")

STEP_DIR = "step_15_tiles"


def _read_chip(
    src: rasterio.DatasetReader,
    row_off: int,
    col_off: int,
    chip_size: int,
    nodata: float,
) -> tuple:
    """Read a chip window, padding with nodata if it extends beyond bounds."""
    src_h, src_w = src.height, src.width

    # Compute actual read window (clipped to raster bounds)
    r0 = max(0, row_off)
    c0 = max(0, col_off)
    r1 = min(src_h, row_off + chip_size)
    c1 = min(src_w, col_off + chip_size)

    if r1 <= r0 or c1 <= c0:
        return np.full((chip_size, chip_size), nodata, dtype=np.float32)

    window = rasterio.windows.Window(c0, r0, c1 - c0, r1 - r0)
    patch = src.read(1, window=window).astype(np.float32)

    # Pad if chip extends beyond raster
    chip = np.full((chip_size, chip_size), nodata, dtype=np.float32)
    dr = r0 - row_off
    dc = c0 - col_off
    chip[dr: dr + patch.shape[0], dc: dc + patch.shape[1]] = patch
    return chip


def _chip_transform(mosaic_transform: Affine, row_off: int, col_off: int) -> Affine:
    """Compute the affine transform for a chip at (row_off, col_off)."""
    return mosaic_transform * Affine.translation(col_off, row_off)


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Chip mosaic TIFs into ML-ready tiles.

    Input:  data/processed/step_13_mosaic/, data/processed/step_14_qa/
    Output: data/processed/step_15_tiles/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    mosaic_dir = processed_dir / "step_13_mosaic"
    qa_dir = processed_dir / "step_14_qa"
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load mosaic config
    mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
    with open(mosaic_config_path) as f:
        mcfg = yaml.safe_load(f)

    nodata = float(mcfg.get("output", {}).get("nodata", -9999.0))
    tiling = mcfg.get("tiling", {})
    chip_size = int(tiling.get("chip_size", 640))
    stride = int(tiling.get("stride", 512))
    min_valid_frac = float(tiling.get("min_valid_frac", 0.5))
    min_sea_frac = float(tiling.get("min_sea_frac", 0.3))
    output_format = tiling.get("output_format", "tif")
    save_empty_label = bool(tiling.get("save_empty_label", True))

    logger.info(
        "Tiling: chip=%d, stride=%d, min_valid=%.2f, min_sea=%.2f",
        chip_size, stride, min_valid_frac, min_sea_frac,
    )

    mosaic_tifs = sorted(mosaic_dir.glob("*_mosaic.tif"))
    if not mosaic_tifs:
        logger.warning("No mosaic TIFs found in %s — run step 13 first", mosaic_dir)
        return []

    all_results = []

    for mosaic_tif in mosaic_tifs:
        mosaic_id = mosaic_tif.stem.replace("_mosaic", "")

        if scene_filter and scene_filter not in mosaic_id:
            logger.debug("Skipping %s (no match for filter '%s')", mosaic_id, scene_filter)
            continue

        # Check QA report
        qa_report_path = qa_dir / f"{mosaic_id}_qa_report.json"
        if qa_report_path.exists():
            qa_report = load_json(qa_report_path)
            if not qa_report.get("overall_pass", True):
                logger.warning("Skipping %s — QA did not pass", mosaic_id)
                continue
        else:
            logger.warning("No QA report for %s — proceeding anyway", mosaic_id)

        # Check if already tiled
        group_dir = out_dir / mosaic_id
        tiling_meta_path = group_dir / "tiling_meta.json"
        if tiling_meta_path.exists() and not force:
            logger.info("Skipping %s (already tiled)", mosaic_id)
            existing = list((group_dir / "images").glob("*.tif"))
            all_results.extend([str(p) for p in existing])
            continue

        images_dir = group_dir / "images"
        labels_dir = group_dir / "labels"
        images_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)

        # Load optional gap mask for sea_frac computation
        gap_mask_path = qa_dir / f"{mosaic_id}_gap_mask.tif"
        gap_mask_data = None
        if gap_mask_path.exists():
            try:
                with rasterio.open(gap_mask_path) as gm:
                    gap_mask_data = gm.read(1).astype(np.uint8)
            except Exception as e:
                logger.warning("Cannot read gap mask %s: %s", gap_mask_path.name, e)

        chip_records = []
        n_written = 0
        n_skipped_valid = 0
        n_skipped_sea = 0

        with rasterio.open(mosaic_tif) as src:
            src_h = src.height
            src_w = src.width
            mosaic_transform = src.transform
            crs = src.crs

            row_offsets = list(range(0, src_h, stride))
            col_offsets = list(range(0, src_w, stride))

            logger.info(
                "  %s: mosaic=%dx%d, grid=%dx%d chips",
                mosaic_id, src_h, src_w,
                len(row_offsets), len(col_offsets),
            )

            for row_off in row_offsets:
                for col_off in col_offsets:
                    chip = _read_chip(src, row_off, col_off, chip_size, nodata)

                    # Valid fraction
                    valid_mask = chip != nodata
                    valid_frac = float(valid_mask.mean())
                    if valid_frac < min_valid_frac:
                        n_skipped_valid += 1
                        continue

                    # Sea fraction
                    if gap_mask_data is not None:
                        r0 = max(0, row_off)
                        c0 = max(0, col_off)
                        r1 = min(src_h, row_off + chip_size)
                        c1 = min(src_w, col_off + chip_size)

                        gm_patch = gap_mask_data[r0:r1, c0:c1]
                        if gm_patch.size > 0:
                            sea_frac = float(gm_patch.mean())
                        else:
                            sea_frac = valid_frac
                    else:
                        sea_frac = valid_frac  # use valid_frac as proxy

                    if sea_frac < min_sea_frac:
                        n_skipped_sea += 1
                        continue

                    # Write chip
                    chip_name = f"{mosaic_id}_r{row_off:06d}_c{col_off:06d}"
                    chip_path = images_dir / f"{chip_name}.{output_format}"
                    chip_transform = _chip_transform(mosaic_transform, row_off, col_off)

                    with rasterio.open(
                        chip_path,
                        "w",
                        driver="GTiff",
                        height=chip_size,
                        width=chip_size,
                        count=1,
                        dtype=np.float32,
                        crs=crs,
                        transform=chip_transform,
                        nodata=nodata,
                        compress="deflate",
                    ) as dst:
                        dst.write(chip, 1)

                    # Write empty label file
                    if save_empty_label:
                        label_path = labels_dir / f"{chip_name}.txt"
                        label_path.write_text("")

                    chip_records.append(
                        {
                            "chip_id": chip_name,
                            "row_off": row_off,
                            "col_off": col_off,
                            "valid_frac": round(valid_frac, 4),
                            "sea_frac": round(sea_frac, 4),
                            "image_path": str(chip_path.relative_to(proj_root)),
                        }
                    )
                    n_written += 1
                    all_results.append(str(chip_path))

        logger.info(
            "  %s: %d chips written, %d skipped (valid_frac), %d skipped (sea_frac)",
            mosaic_id, n_written, n_skipped_valid, n_skipped_sea,
        )

        # Write chips_index.csv
        csv_path = group_dir / "chips_index.csv"
        if chip_records:
            fieldnames = list(chip_records[0].keys())
            with open(csv_path, "w", newline="") as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(chip_records)
            logger.info("  chips_index.csv written: %d rows", len(chip_records))
        else:
            csv_path.write_text("chip_id,row_off,col_off,valid_frac,sea_frac,image_path\n")
            logger.warning("  No chips passed filtering for %s", mosaic_id)

        # Write tiling_meta.json
        tiling_meta = {
            "mosaic_id": mosaic_id,
            "mosaic_tif": str(mosaic_tif.relative_to(proj_root)),
            "chip_size": chip_size,
            "stride": stride,
            "min_valid_frac": min_valid_frac,
            "min_sea_frac": min_sea_frac,
            "n_chips_written": n_written,
            "n_skipped_valid_frac": n_skipped_valid,
            "n_skipped_sea_frac": n_skipped_sea,
            "output_dir": str(group_dir.relative_to(proj_root)),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        save_json(tiling_meta, tiling_meta_path)
        logger.info("  tiling_meta.json written")

    return all_results
