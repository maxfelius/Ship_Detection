"""
Step 05 — Thermal Noise Removal

Subtract the thermal noise floor from sigma0 intensity using the noise LUT
stored in the noise annotation XML (ESA algorithm).

The noiseRangeLut values are in DN² units. To subtract from sigma0 (which is
already calibrated), the noise must first be divided by the calibration LUT²:

  noise_sigma0 = noiseRangeLut / sigmaNought²
  sigma0_denoised = max(sigma0 - noise_sigma0, 0)

FALLBACK: If noise XML is missing or fails to parse, pass through with warning.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml
from scipy.interpolate import RectBivariateSpline

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, load_npz, save_npz
from pipeline.utils.metadata import get_noise_xml, get_calibration_xml
from pipeline.step_03_calibration import parse_calibration_lut

logger = get_logger("step_05")


def parse_noise_lut(noise_xml: Path) -> tuple:
    """
    Parse noise range LUT from noise annotation XML.
    Returns: (lines, pixels_ref, noise_2d) - similar format to calibration LUT.
    """
    tree = ET.parse(noise_xml)
    root = tree.getroot()

    nrvs = root.findall(".//noiseRangeVector")
    if not nrvs:
        raise ValueError(f"No noiseRangeVector elements found in {noise_xml}")

    lines = []
    pixel_arrays = []
    lut_arrays = []

    for nrv in nrvs:
        line = int(nrv.findtext("line", 0))
        pixels = list(map(int, nrv.findtext("pixel", "").split()))
        lut = list(map(float, nrv.findtext("noiseRangeLut", "").split()))

        if not pixels or not lut:
            continue
        if len(pixels) != len(lut):
            # Interpolate to match
            lut = list(np.interp(pixels, np.arange(len(lut)), lut))

        lines.append(line)
        pixel_arrays.append(pixels)
        lut_arrays.append(lut)

    if not lines:
        raise ValueError("No valid noise range vectors parsed")

    pixels_ref = np.array(pixel_arrays[0])
    noise_2d = np.array([
        np.interp(pixels_ref, np.array(pa), np.array(la))
        for pa, la in zip(pixel_arrays, lut_arrays)
    ], dtype=np.float64)

    return np.array(lines, dtype=np.float64), pixels_ref, noise_2d


def interpolate_noise_lut(n_lines: int, n_samples: int,
                          lines: np.ndarray, pixels: np.ndarray,
                          noise_2d: np.ndarray) -> np.ndarray:
    """Interpolate sparse noise LUT to full image grid."""
    min_line = lines.min()
    norm_lines = lines - min_line

    lut_rows = np.clip(norm_lines, 0, n_lines - 1)
    lut_cols = np.clip(pixels.astype(np.float64), 0, n_samples - 1)

    _, unique_row_idx = np.unique(lut_rows, return_index=True)
    _, unique_col_idx = np.unique(lut_cols, return_index=True)

    lut_rows_u = lut_rows[unique_row_idx]
    lut_cols_u = lut_cols[unique_col_idx]
    noise_2d_u = noise_2d[np.ix_(unique_row_idx, unique_col_idx)]

    img_rows = np.arange(n_lines, dtype=np.float64)
    img_cols = np.arange(n_samples, dtype=np.float64)

    if len(lut_rows_u) < 2 or len(lut_cols_u) < 2:
        logger.warning("Too few noise LUT points; using mean noise value")
        return np.full((n_lines, n_samples), np.nanmean(noise_2d), dtype=np.float32)

    kx = min(3, len(lut_rows_u) - 1)
    ky = min(3, len(lut_cols_u) - 1)
    spline = RectBivariateSpline(lut_rows_u, lut_cols_u, noise_2d_u, kx=kx, ky=ky)
    noise_interp = spline(img_rows, img_cols)
    return noise_interp.astype(np.float32)


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 05: thermal noise removal."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    deb_dir = processed_dir / "step_04_deburst"
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_05_thermal_noise"

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Thermal noise removal for %d bursts", len(sel_files))
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_scene_dir = output_dir / scene_id
        output_npz = output_scene_dir / f"{scene_id}_{subswath}_{pol}_denoised.npz"

        if output_npz.exists() and not force:
            logger.debug("Already exists: %s", output_npz)
            results.append(str(output_npz.relative_to(PROJ_ROOT)))
            continue

        deb_npz = deb_dir / scene_id / f"{scene_id}_{subswath}_{pol}_debursted.npz"
        if not deb_npz.exists():
            logger.error("Debursted NPZ not found: %s", deb_npz)
            continue

        data = load_npz(deb_npz)
        sigma0 = data["sigma0"].copy()
        azimuth_time = data["azimuth_time"]
        range_time = data["range_time"]
        n_lines, n_samples = sigma0.shape

        # Find noise XML
        safe_dir = PROJ_ROOT / entry["safe_path"]
        noise_xml = get_noise_xml(safe_dir)

        noise_lut_full = None
        if noise_xml is None:
            logger.warning("%s %s %s: No noise XML found; skipping noise removal", scene_id, subswath, pol)
        else:
            try:
                # Parse noise LUT (values in DN² units)
                n_lines_noise, n_pixels_noise, noise_2d = parse_noise_lut(noise_xml)
                noise_dn2 = interpolate_noise_lut(n_lines, n_samples, n_lines_noise, n_pixels_noise, noise_2d)

                # Parse calibration LUT (sigmaNought, in DN units) to convert noise to sigma0 units
                cal_xml = get_calibration_xml(safe_dir)
                if cal_xml is not None:
                    cal_lines, cal_pixels, cal_sigma_2d = parse_calibration_lut(cal_xml)
                    # Interpolate calibration LUT to full image grid
                    sigma_nought = interpolate_noise_lut(n_lines, n_samples, cal_lines, cal_pixels, cal_sigma_2d)
                    sigma_nought_sq = np.where(sigma_nought > 0, sigma_nought ** 2, 1.0).astype(np.float64)
                    # noise in sigma0 units = noiseRangeLut / sigmaNought²
                    noise_lut_full = (noise_dn2.astype(np.float64) / sigma_nought_sq).astype(np.float32)
                    logger.info(
                        "%s %s %s: Noise LUT (sigma0 units) range=[%.2e, %.2e]",
                        scene_id, subswath, pol,
                        float(noise_lut_full.min()), float(noise_lut_full.max())
                    )
                else:
                    logger.warning("%s %s %s: No calibration XML; using raw noise LUT (may be incorrect scale)", scene_id, subswath, pol)
                    noise_lut_full = noise_dn2
            except Exception as e:
                logger.warning(
                    "%s %s %s: Failed to parse noise LUT (%s); skipping noise removal",
                    scene_id, subswath, pol, e
                )

        if noise_lut_full is not None:
            # sigma0_denoised = max(sigma0 - noise_sigma0, 0)
            sigma0_denoised = np.maximum(sigma0.astype(np.float64) - noise_lut_full.astype(np.float64), 0.0).astype(np.float32)
            # SNR = sigma0 / noise
            with np.errstate(divide='ignore', invalid='ignore'):
                snr = np.where(noise_lut_full > 0, sigma0.astype(np.float32) / noise_lut_full, 0.0).astype(np.float32)
        else:
            sigma0_denoised = sigma0
            snr = np.ones_like(sigma0)

        logger.info(
            "%s %s %s: After denoising: shape=%s, mean=%.2e",
            scene_id, subswath, pol, sigma0_denoised.shape, float(np.nanmean(sigma0_denoised))
        )

        output_scene_dir.mkdir(parents=True, exist_ok=True)
        save_npz(
            output_npz,
            sigma0=sigma0_denoised,
            snr=snr,
            azimuth_time=azimuth_time,
            range_time=range_time,
        )
        results.append(str(output_npz.relative_to(PROJ_ROOT)))
        meta_records.append({
            "scene_id": scene_id,
            "subswath": subswath,
            "polarization": pol,
            "noise_removed": noise_lut_full is not None,
            "status": "ok",
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, output_dir / "thermal_noise_meta.json")
    logger.info("Thermal noise step complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 05: Thermal noise removal")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
