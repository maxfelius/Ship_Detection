"""
Step 06 — Valid Pixel Mask

Build a per-pixel valid data mask from firstValidSample/lastValidSample in the
annotation XML. Set invalid pixels to NaN.

Each line in the burst has a firstValidSample and lastValidSample value.
Values of -1 indicate the entire line is invalid.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, load_npz, save_npz, save_npy
from pipeline.utils.metadata import get_annotation_xml

logger = get_logger("step_06")


def build_valid_mask(annotation_xml: Path, n_lines: int, n_samples: int) -> np.ndarray:
    """
    Build a boolean valid pixel mask from annotation XML.
    True = valid data, False = border/invalid.

    firstValidSample / lastValidSample: space-separated ints per line.
    Value -1 means the entire line is invalid.
    """
    tree = ET.parse(annotation_xml)
    root = tree.getroot()

    bursts = root.findall(".//burst")
    if not bursts:
        logger.warning("No burst elements found in annotation XML; returning all-valid mask")
        return np.ones((n_lines, n_samples), dtype=bool)

    # For single-burst products
    burst = bursts[0]
    fvs_text = burst.findtext("firstValidSample", "")
    lvs_text = burst.findtext("lastValidSample", "")

    if not fvs_text or not lvs_text:
        logger.warning("No firstValidSample/lastValidSample found; returning all-valid mask")
        return np.ones((n_lines, n_samples), dtype=bool)

    fvs = list(map(int, fvs_text.split()))
    lvs = list(map(int, lvs_text.split()))

    mask = np.zeros((n_lines, n_samples), dtype=bool)

    # The arrays may have fewer entries than n_lines (burst may be shorter)
    n_mask_lines = min(len(fvs), len(lvs), n_lines)

    for line_idx in range(n_mask_lines):
        fv = fvs[line_idx]
        lv = lvs[line_idx]
        if fv < 0 or lv < 0:
            # Entire line is invalid
            continue
        fv = max(0, min(fv, n_samples - 1))
        lv = max(0, min(lv, n_samples - 1))
        if fv <= lv:
            mask[line_idx, fv:lv + 1] = True

    valid_fraction = mask.sum() / mask.size
    logger.debug("Valid mask: %.1f%% of pixels are valid", valid_fraction * 100)
    return mask


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 06: valid pixel mask."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    noise_dir = processed_dir / "step_05_thermal_noise"
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_06_valid_mask"

    border_erosion = config.get("valid_mask", {}).get("border_erosion_pixels", 0)

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Valid mask for %d bursts (border erosion = %d px)", len(sel_files), border_erosion)
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_scene_dir = output_dir / scene_id
        output_npz = output_scene_dir / f"{scene_id}_{subswath}_{pol}_valid.npz"
        mask_path = output_scene_dir / f"{scene_id}_{subswath}_valid_mask.npy"

        if output_npz.exists() and not force:
            logger.debug("Already exists: %s", output_npz)
            results.append(str(output_npz.relative_to(PROJ_ROOT)))
            continue

        noise_npz = noise_dir / scene_id / f"{scene_id}_{subswath}_{pol}_denoised.npz"
        if not noise_npz.exists():
            logger.error("Denoised NPZ not found: %s", noise_npz)
            continue

        data = load_npz(noise_npz)
        sigma0 = data["sigma0"].copy().astype(np.float32)
        azimuth_time = data["azimuth_time"]
        range_time = data["range_time"]
        n_lines, n_samples = sigma0.shape

        safe_dir = PROJ_ROOT / entry["safe_path"]
        ann_xml = get_annotation_xml(safe_dir)

        if ann_xml is None:
            logger.warning("%s: No annotation XML; skipping valid mask", scene_id)
            valid_mask = np.ones((n_lines, n_samples), dtype=bool)
        else:
            try:
                valid_mask = build_valid_mask(ann_xml, n_lines, n_samples)
            except Exception as e:
                logger.warning("%s: Failed to build valid mask (%s); using all-valid", scene_id, e)
                valid_mask = np.ones((n_lines, n_samples), dtype=bool)

        # Optional border erosion
        if border_erosion > 0:
            try:
                from scipy.ndimage import binary_erosion
                struct = np.ones((border_erosion * 2 + 1, border_erosion * 2 + 1), dtype=bool)
                valid_mask = binary_erosion(valid_mask, structure=struct)
                logger.debug("Applied border erosion of %d pixels", border_erosion)
            except Exception as e:
                logger.warning("Border erosion failed: %s", e)

        # Apply mask: set invalid pixels to NaN
        sigma0[~valid_mask] = np.nan

        valid_fraction = valid_mask.sum() / valid_mask.size
        logger.info(
            "%s %s %s: Valid=%.1f%%, NaN pixels=%d",
            scene_id, subswath, pol,
            valid_fraction * 100,
            int((~valid_mask).sum())
        )

        output_scene_dir.mkdir(parents=True, exist_ok=True)
        save_npz(output_npz, sigma0=sigma0, azimuth_time=azimuth_time, range_time=range_time)
        save_npy(mask_path, valid_mask)

        results.append(str(output_npz.relative_to(PROJ_ROOT)))
        meta_records.append({
            "scene_id": scene_id,
            "subswath": subswath,
            "polarization": pol,
            "valid_fraction": float(valid_fraction),
            "shape": list(sigma0.shape),
            "status": "ok",
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, output_dir / "valid_mask_meta.json")
    logger.info("Valid mask step complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 06: Valid pixel mask")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
