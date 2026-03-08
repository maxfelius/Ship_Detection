"""
Step 13 — Mosaic

Merge all aligned scenes for a mosaic group into a single continuous COG
using the configured overlap resolution strategy.

Input:  data/processed/step_12_align/{mosaic_id}/align_meta.json
Output: data/processed/step_13_mosaic/{mosaic_id}_mosaic.tif
        data/processed/step_13_mosaic/{mosaic_id}_mosaic_meta.json
"""

import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import rasterio.merge
import rasterio.shutil
import yaml
from rasterio.crs import CRS
from rasterio.enums import Resampling

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_13")

STEP_DIR = "step_13_mosaic"

# rasterio.merge strategy names
_MERGE_METHOD = {
    "latest": "last",   # rasterio: last source wins (ordered latest first)
    "mean": None,       # custom
    "max": "max",       # rasterio built-in
    "median": None,     # custom
}


def _write_cog(
    path: Path,
    data: np.ndarray,
    transform,
    crs: CRS,
    nodata: float = -9999.0,
    compress: str = "deflate",
    blocksize: int = 512,
    overview_levels: list = None,
    tags: dict = None,
) -> None:
    """Write a 2D or 3D numpy array as a Cloud-Optimized GeoTIFF (no rio-cogeo)."""
    if overview_levels is None:
        overview_levels = [2, 4, 8, 16, 32]

    if data.ndim == 2:
        data = data[np.newaxis, ...]  # (1, H, W)

    n_bands, height, width = data.shape
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": n_bands,
        "dtype": "float32",
        "crs": crs,
        "transform": transform,
        "nodata": nodata,
    }

    # Step 1: write to a temporary file
    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    logger.debug("Writing temp GeoTIFF: %s", tmp_path)
    with rasterio.open(tmp_path, "w", **profile) as dst:
        for i in range(n_bands):
            dst.write(data[i].astype(np.float32), i + 1)
        if tags:
            dst.update_tags(**tags)

    # Step 2: build overviews on the temp file
    valid_levels = [
        lvl for lvl in overview_levels
        if height // lvl >= 64 and width // lvl >= 64
    ]
    logger.debug("Building overviews: %s", valid_levels)
    with rasterio.open(tmp_path, "r+") as dst:
        if valid_levels:
            dst.build_overviews(valid_levels, Resampling.average)
            dst.update_tags(ns="rio_overview", resampling="average")

    # Step 3: copy with COG settings (COPY_SRC_OVERVIEWS embeds the overviews)
    logger.debug("Writing COG to: %s", path)
    cog_profile = profile.copy()
    cog_profile.update(
        {
            "compress": compress.upper(),
            "blockxsize": blocksize,
            "blockysize": blocksize,
            "tiled": True,
            "copy_src_overviews": True,
            "interleave": "band",
        }
    )
    rasterio.shutil.copy(str(tmp_path), str(path), **cog_profile)

    # Clean up temp file
    tmp_path.unlink(missing_ok=True)
    logger.debug("COG written: %s (bands=%d, shape=%dx%d)", path.name, n_bands, height, width)


def _merge_custom(datasets: list, strategy: str, nodata: float) -> tuple:
    """Merge datasets using mean or median strategy."""
    # Use rasterio.merge to get the target extent/transform first
    merged, merged_transform = rasterio.merge.merge(datasets, nodata=nodata, method="first")

    # Stack all scene data aligned to the common grid
    stack = []
    for ds in datasets:
        arr, _ = rasterio.merge.merge([ds], nodata=nodata)
        stack.append(arr)

    stack_arr = np.stack(stack, axis=0)  # (n, bands, H, W)
    valid = stack_arr != nodata

    out = np.full_like(merged, nodata, dtype=np.float32)
    for b in range(merged.shape[0]):
        b_stack = stack_arr[:, b, :, :]   # (n, H, W)
        b_valid = valid[:, b, :, :]
        any_valid = b_valid.any(axis=0)

        b_stack_masked = np.where(b_valid, b_stack.astype(np.float64), np.nan)

        if strategy == "mean":
            result = np.nanmean(b_stack_masked, axis=0)
        elif strategy == "median":
            result = np.nanmedian(b_stack_masked, axis=0)
        else:
            result = np.nanmean(b_stack_masked, axis=0)

        out[b] = np.where(any_valid, result.astype(np.float32), nodata)

    return out, merged_transform


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Merge aligned scenes into a COG per mosaic group.

    Input:  data/processed/step_12_align/
    Output: data/processed/step_13_mosaic/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    align_dir = processed_dir / "step_12_align"
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load mosaic config
    mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
    with open(mosaic_config_path) as f:
        mcfg = yaml.safe_load(f)

    strategy = mcfg.get("overlap", {}).get("resolution_strategy", "max")
    nodata = float(mcfg.get("output", {}).get("nodata", -9999.0))
    compress = mcfg.get("output", {}).get("compress", "deflate")
    blocksize = int(mcfg.get("output", {}).get("cog_blocksize", 512))
    overview_levels = mcfg.get("output", {}).get("overviews", [2, 4, 8, 16, 32])
    tgt_crs_str = mcfg.get("output", {}).get("crs", "EPSG:4326")
    tgt_crs = CRS.from_string(tgt_crs_str)

    logger.info(
        "Mosaic strategy: %s | compress: %s | blocksize: %d", strategy, compress, blocksize
    )

    # Discover all mosaic groups from align_meta.json files
    align_meta_files = sorted(align_dir.glob("*/align_meta.json"))

    if not align_meta_files:
        logger.warning("No align_meta.json files found in %s — run step 12 first", align_dir)
        return []

    results = []

    for meta_path in align_meta_files:
        align_meta = load_json(meta_path)
        mosaic_id = align_meta["mosaic_id"]

        if scene_filter and scene_filter not in mosaic_id:
            logger.debug("Skipping group %s (no match for filter '%s')", mosaic_id, scene_filter)
            continue

        out_tif = out_dir / f"{mosaic_id}_mosaic.tif"
        out_meta_json = out_dir / f"{mosaic_id}_mosaic_meta.json"

        if out_tif.exists() and out_meta_json.exists() and not force:
            logger.info("Skipping %s (mosaic already exists)", mosaic_id)
            results.append(str(out_tif))
            continue

        # Collect aligned file paths
        aligned_paths = [proj_root / p for p in align_meta.get("aligned_tif_paths", [])]
        if not aligned_paths:
            aligned_paths = [
                proj_root / s["aligned"] for s in align_meta.get("input_scenes", [])
            ]

        existing = [p for p in aligned_paths if p.exists()]
        if not existing:
            logger.error(
                "No aligned TIF files found for %s — run step 12 first", mosaic_id
            )
            continue

        logger.info(
            "  Merging %s: %d source(s), strategy=%s", mosaic_id, len(existing), strategy
        )

        datasets = []
        try:
            datasets = [rasterio.open(p) for p in existing]

            rasterio_method = _MERGE_METHOD.get(strategy, "first")
            if rasterio_method is not None:
                # For "latest", sort datasets in reverse chronological order so "last" = latest
                if strategy == "latest":
                    merge_datasets = list(reversed(datasets))
                    merged, merged_transform = rasterio.merge.merge(
                        merge_datasets, nodata=nodata, method="last"
                    )
                else:
                    merged, merged_transform = rasterio.merge.merge(
                        datasets, nodata=nodata, method=rasterio_method
                    )
            else:
                merged, merged_transform = _merge_custom(datasets, strategy, nodata)

        except Exception as e:
            logger.error("Merge failed for %s: %s", mosaic_id, e)
            for ds in datasets:
                try:
                    ds.close()
                except Exception:
                    pass
            continue
        finally:
            for ds in datasets:
                try:
                    ds.close()
                except Exception:
                    pass

        # merged shape: (bands, H, W)
        n_bands, height, width = merged.shape
        valid_mask = merged != nodata
        valid_frac = float(valid_mask.any(axis=0).mean())

        logger.info(
            "  %s: merged shape=%dx%d, bands=%d, valid=%.1f%%",
            mosaic_id, height, width, n_bands, 100 * valid_frac,
        )

        # Build tags
        input_scene_ids = [
            Path(s["original"]).stem for s in align_meta.get("input_scenes", [])
        ]
        tags = {
            "mosaic_id": mosaic_id,
            "overlap_strategy": strategy,
            "pipeline_version": "0.1.0",
            "input_scene_count": str(len(existing)),
            "processing_date": datetime.now(timezone.utc).isoformat(),
        }

        # Write COG
        _write_cog(
            path=out_tif,
            data=merged,
            transform=merged_transform,
            crs=tgt_crs,
            nodata=nodata,
            compress=compress,
            blocksize=blocksize,
            overview_levels=overview_levels,
            tags=tags,
        )
        logger.info("  COG written: %s", out_tif.name)

        # Write meta JSON
        with rasterio.open(out_tif) as ds:
            b = ds.bounds
            out_bounds = [b.left, b.bottom, b.right, b.top]
            out_shape = [ds.height, ds.width]

        mosaic_meta = {
            "mosaic_id": mosaic_id,
            "output_path": str(out_tif.relative_to(proj_root)),
            "overlap_strategy": strategy,
            "input_scene_count": len(existing),
            "input_scenes": input_scene_ids,
            "bounds": out_bounds,
            "shape": out_shape,
            "valid_pixel_fraction": round(valid_frac, 4),
            "cog_compliant": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        save_json(mosaic_meta, out_meta_json)
        logger.info("  Meta written: %s", out_meta_json.name)
        results.append(str(out_tif))

    return results
