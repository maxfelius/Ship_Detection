"""
Step 03 — Calibration

Convert raw complex DN pixel values to physical backscatter intensity (sigma0).
Applies the radiometric calibration LUT from the calibration XML.

Formula: sigma0 = |DN|^2 / LUT^2

FALLBACK implementation: reads TIFF directly (no xarray-sentinel needed),
parses calibration LUT from calibration XML.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
import yaml
from scipy.interpolate import RectBivariateSpline

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, save_npz
from pipeline.utils.metadata import get_calibration_xml, get_measurement_tiff

logger = get_logger("step_03")


def parse_calibration_lut(cal_xml: Path) -> tuple:
    """
    Parse sigmaNought calibration LUT from calibration XML.
    Returns: (lines, pixels_2d, sigma_nought_2d) where lines and pixels are
    1D arrays, and sigma_nought is a 2D array [n_lines x n_pixels_per_line].
    """
    tree = ET.parse(cal_xml)
    root = tree.getroot()

    cvs = root.findall(".//calibrationVector")
    if not cvs:
        raise ValueError(f"No calibrationVector elements found in {cal_xml}")

    lines = []
    pixel_arrays = []
    sigma_arrays = []

    for cv in cvs:
        line = int(cv.findtext("line", 0))
        pixels = list(map(int, cv.findtext("pixel", "").split()))
        sigma = list(map(float, cv.findtext("sigmaNought", "").split()))

        if len(pixels) != len(sigma):
            logger.warning("Pixel/sigma length mismatch at line %d, skipping", line)
            continue

        lines.append(line)
        pixel_arrays.append(pixels)
        sigma_arrays.append(sigma)

    if not lines:
        raise ValueError("No valid calibration vectors parsed")

    # All pixel arrays should be the same length
    n_pix = len(pixel_arrays[0])
    # Standardise to same pixel count
    pixels_ref = np.array(pixel_arrays[0])
    sigma_2d = np.array([
        np.interp(pixels_ref, np.array(pa), np.array(sa))
        for pa, sa in zip(pixel_arrays, sigma_arrays)
    ], dtype=np.float64)

    return np.array(lines, dtype=np.float64), pixels_ref, sigma_2d


def apply_calibration(dn_complex: np.ndarray, lines: np.ndarray, pixels: np.ndarray,
                      sigma_2d: np.ndarray) -> np.ndarray:
    """
    Apply calibration LUT to complex DN array.
    sigma0 = |DN|^2 / LUT^2

    The LUT is defined at sparse (line, pixel) points and must be interpolated
    to cover every pixel in the array.
    """
    n_lines, n_samples = dn_complex.shape

    # Normalise annotation line numbers to image row indices
    min_line = lines.min()
    norm_lines = lines - min_line

    # Image row / column indices
    img_rows = np.arange(n_lines, dtype=np.float64)
    img_cols = np.arange(n_samples, dtype=np.float64)

    # Build a grid from LUT lines × LUT pixels
    lut_rows = norm_lines  # shape (n_lut_lines,)
    lut_cols = pixels.astype(np.float64)  # shape (n_lut_pixels,)

    # Clip to valid image extent
    lut_rows = np.clip(lut_rows, 0, n_lines - 1)
    lut_cols = np.clip(lut_cols, 0, n_samples - 1)

    # Ensure monotonically increasing (required for RectBivariateSpline)
    # Deduplicate
    _, unique_row_idx = np.unique(lut_rows, return_index=True)
    _, unique_col_idx = np.unique(lut_cols, return_index=True)

    lut_rows_u = lut_rows[unique_row_idx]
    lut_cols_u = lut_cols[unique_col_idx]
    sigma_2d_u = sigma_2d[np.ix_(unique_row_idx, unique_col_idx)]

    if len(lut_rows_u) < 2 or len(lut_cols_u) < 2:
        # Not enough points for spline; use mean value
        logger.warning("Too few LUT points for spline; using mean calibration value")
        mean_lut = np.nanmean(sigma_2d)
        sigma_interp = np.full((n_lines, n_samples), mean_lut, dtype=np.float64)
    else:
        kx = min(3, len(lut_rows_u) - 1)
        ky = min(3, len(lut_cols_u) - 1)
        spline = RectBivariateSpline(lut_rows_u, lut_cols_u, sigma_2d_u, kx=kx, ky=ky)
        sigma_interp = spline(img_rows, img_cols)

    # sigma0 = |DN|^2 / LUT^2
    intensity = (np.abs(dn_complex) ** 2).astype(np.float64)
    lut_sq = sigma_interp ** 2
    lut_sq = np.where(lut_sq > 0, lut_sq, 1.0)  # avoid division by zero

    sigma0 = (intensity / lut_sq).astype(np.float32)
    return sigma0


def process_burst(entry: dict, output_dir: Path, force: bool = False) -> Path:
    """Process calibration for one burst .SAFE entry."""
    scene_id = entry["scene_id"]
    subswath = entry["subswath"]
    pol = entry["polarization"]

    output_scene_dir = output_dir / scene_id
    output_npz = output_scene_dir / f"{scene_id}_{subswath}_{pol}_sigma0.npz"

    if output_npz.exists() and not force:
        logger.debug("Already exists: %s", output_npz)
        return output_npz

    safe_dir = PROJ_ROOT / entry["safe_path"]
    tiff_path = get_measurement_tiff(safe_dir)
    cal_xml = get_calibration_xml(safe_dir)

    if tiff_path is None:
        raise FileNotFoundError(f"No measurement TIFF in {safe_dir}")
    if cal_xml is None:
        raise FileNotFoundError(f"No calibration XML in {safe_dir}/annotation/calibration/")

    # Load complex DN data
    with rasterio.open(tiff_path) as src:
        dn_complex = src.read(1).astype(np.complex64)
        n_lines, n_samples = src.shape

    logger.info(
        "%s %s %s: Loaded TIFF shape=%s, max_abs=%.1f",
        scene_id, subswath, pol, dn_complex.shape, np.abs(dn_complex).max()
    )

    # Parse calibration LUT
    try:
        lines, pixels, sigma_2d = parse_calibration_lut(cal_xml)
    except Exception as e:
        logger.error("Failed to parse calibration LUT for %s: %s", scene_id, e)
        raise

    # Apply calibration
    sigma0 = apply_calibration(dn_complex, lines, pixels, sigma_2d)

    logger.info(
        "%s %s %s: sigma0 range=[%.2e, %.2e], mean=%.2e",
        scene_id, subswath, pol,
        float(np.nanmin(sigma0)), float(np.nanmax(sigma0)), float(np.nanmean(sigma0))
    )

    # Build coordinate arrays
    # azimuth_time: line index (no absolute time available without xarray-sentinel)
    azimuth_time = np.arange(n_lines, dtype=np.float64)
    # range_time: sample index (proxy)
    range_time = np.arange(n_samples, dtype=np.float64)

    output_scene_dir.mkdir(parents=True, exist_ok=True)
    save_npz(output_npz, sigma0=sigma0, azimuth_time=azimuth_time, range_time=range_time)
    logger.info("Saved: %s", output_npz)
    return output_npz


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 03: calibration."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_03_calibration"

    if not sel_dir.exists():
        logger.error("Burst selection dir not found: %s", sel_dir)
        return []

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Calibrating %d selected bursts", len(sel_files))
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        try:
            out_npz = process_burst(entry, output_dir, force=force)
            results.append(str(out_npz.relative_to(PROJ_ROOT)))
            meta_records.append({
                "scene_id": scene_id,
                "output": str(out_npz.relative_to(PROJ_ROOT)),
                "status": "ok",
            })
        except Exception as e:
            logger.error("Failed calibration for %s: %s", scene_id, e)
            meta_records.append({
                "scene_id": scene_id,
                "status": "error",
                "error": str(e),
            })

    # Save meta
    meta_path = output_dir / "calibration_meta.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, meta_path)

    logger.info("Calibration complete: %d/%d succeeded", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 03: Calibration")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
