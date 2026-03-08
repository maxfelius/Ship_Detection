"""
Step 14 — Quality Assessment

For each mosaic, compute statistics on valid pixels and write a QA report.
Optionally writes a gap mask GeoTIFF and a histogram PNG.

Input:  data/processed/step_13_mosaic/{mosaic_id}_mosaic.tif
Output: data/processed/step_14_qa/{mosaic_id}_qa_report.json
        data/processed/step_14_qa/{mosaic_id}_gap_mask.tif
        data/processed/step_14_qa/{mosaic_id}_histogram.png  (if matplotlib available)
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_14")

STEP_DIR = "step_14_qa"

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _HAS_MATPLOTLIB = True
except ImportError:
    _HAS_MATPLOTLIB = False
    logger.warning("matplotlib not available — skipping histogram plots")


def _write_gap_mask(mask_path: Path, valid_mask: np.ndarray, transform, crs) -> None:
    """Write a uint8 gap mask (1=valid, 0=nodata)."""
    mask_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        mask_path,
        "w",
        driver="GTiff",
        height=valid_mask.shape[0],
        width=valid_mask.shape[1],
        count=1,
        dtype=np.uint8,
        crs=crs,
        transform=transform,
        compress="deflate",
    ) as dst:
        dst.write(valid_mask.astype(np.uint8), 1)


def _write_histogram(hist_path: Path, values: np.ndarray, mosaic_id: str) -> None:
    """Write a histogram PNG of pixel values."""
    try:
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.hist(values, bins=100, color="steelblue", alpha=0.8, edgecolor="none")
        ax.set_xlabel("sigma0 (dB)")
        ax.set_ylabel("Pixel count")
        ax.set_title(f"Mosaic {mosaic_id} — valid pixel distribution")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        fig.savefig(hist_path, dpi=100)
        plt.close(fig)
        logger.debug("Histogram written: %s", hist_path.name)
    except Exception as e:
        logger.warning("Could not write histogram: %s", e)


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Compute QA statistics for each mosaic.

    Input:  data/processed/step_13_mosaic/
    Output: data/processed/step_14_qa/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    mosaic_dir = processed_dir / "step_13_mosaic"
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load mosaic config
    mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
    with open(mosaic_config_path) as f:
        mcfg = yaml.safe_load(f)

    nodata = float(mcfg.get("output", {}).get("nodata", -9999.0))

    mosaic_tifs = sorted(mosaic_dir.glob("*_mosaic.tif"))
    if not mosaic_tifs:
        logger.warning("No mosaic TIFs found in %s — run step 13 first", mosaic_dir)
        return []

    logger.info("Running QA on %d mosaic(s)", len(mosaic_tifs))
    results = []

    for mosaic_tif in mosaic_tifs:
        # Derive mosaic_id from filename: {mosaic_id}_mosaic.tif
        mosaic_id = mosaic_tif.stem.replace("_mosaic", "")

        if scene_filter and scene_filter not in mosaic_id:
            logger.debug("Skipping %s (no match for filter '%s')", mosaic_id, scene_filter)
            continue

        qa_report_path = out_dir / f"{mosaic_id}_qa_report.json"
        gap_mask_path = out_dir / f"{mosaic_id}_gap_mask.tif"

        if qa_report_path.exists() and gap_mask_path.exists() and not force:
            logger.info("Skipping %s (QA already exists)", mosaic_id)
            results.append(str(qa_report_path))
            continue

        try:
            with rasterio.open(mosaic_tif) as ds:
                data = ds.read(1).astype(np.float32)
                transform = ds.transform
                crs = ds.crs
                height, width = ds.height, ds.width

        except Exception as e:
            logger.error("Cannot open %s: %s", mosaic_tif.name, e)
            continue

        valid_mask = data != nodata
        n_valid = int(valid_mask.sum())
        n_total = data.size
        valid_pixel_fraction = n_valid / n_total if n_total > 0 else 0.0

        if n_valid > 0:
            vals = data[valid_mask]
            stats = {
                "mean": float(np.mean(vals)),
                "std": float(np.std(vals)),
                "min": float(np.min(vals)),
                "max": float(np.max(vals)),
                "p5": float(np.percentile(vals, 5)),
                "p25": float(np.percentile(vals, 25)),
                "p50": float(np.percentile(vals, 50)),
                "p75": float(np.percentile(vals, 75)),
                "p95": float(np.percentile(vals, 95)),
            }
        else:
            stats = {k: None for k in ["mean", "std", "min", "max", "p5", "p25", "p50", "p75", "p95"]}

        overall_pass = valid_pixel_fraction > 0.01

        logger.info(
            "  %s: valid=%.1f%%, mean=%.2f dB, overall_pass=%s",
            mosaic_id,
            100 * valid_pixel_fraction,
            stats["mean"] if stats["mean"] is not None else float("nan"),
            overall_pass,
        )

        # Write gap mask
        _write_gap_mask(gap_mask_path, valid_mask, transform, crs)
        logger.debug("Gap mask written: %s", gap_mask_path.name)

        # Write histogram (if matplotlib available)
        if _HAS_MATPLOTLIB and n_valid > 0:
            hist_path = out_dir / f"{mosaic_id}_histogram.png"
            _write_histogram(hist_path, data[valid_mask], mosaic_id)

        # Write QA report
        qa_report = {
            "mosaic_id": mosaic_id,
            "mosaic_tif": str(mosaic_tif.relative_to(proj_root)),
            "shape": [height, width],
            "n_valid_pixels": n_valid,
            "n_total_pixels": n_total,
            "valid_pixel_fraction": round(valid_pixel_fraction, 6),
            "overall_pass": overall_pass,
            "statistics": {k: (round(v, 4) if v is not None else None) for k, v in stats.items()},
            "gap_mask_path": str(gap_mask_path.relative_to(proj_root)),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        save_json(qa_report, qa_report_path)
        logger.info("  QA report written: %s", qa_report_path.name)
        results.append(str(qa_report_path))

    return results
