"""
Step 04 — Deburst

In the standard pipeline, debursting stitches multiple bursts into a continuous
sub-swath image. Since each .SAFE here is already a single burst, this step
simply passes through the calibrated data (no stitching needed).

The output format matches the expected deburst schema for downstream steps.
"""

import sys
from pathlib import Path

import numpy as np
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, load_npz, save_npz

logger = get_logger("step_04")


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 04: deburst (pass-through for single-burst .SAFE files)."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    cal_dir = processed_dir / "step_03_calibration"
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_04_deburst"

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Deburst (pass-through) for %d bursts", len(sel_files))
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_scene_dir = output_dir / scene_id
        output_npz = output_scene_dir / f"{scene_id}_{subswath}_{pol}_debursted.npz"

        if output_npz.exists() and not force:
            logger.debug("Already exists: %s", output_npz)
            results.append(str(output_npz.relative_to(PROJ_ROOT)))
            continue

        # Find calibrated .npz
        cal_npz = cal_dir / scene_id / f"{scene_id}_{subswath}_{pol}_sigma0.npz"
        if not cal_npz.exists():
            logger.error("Calibrated NPZ not found: %s", cal_npz)
            meta_records.append({"scene_id": scene_id, "status": "error",
                                  "error": f"Missing: {cal_npz}"})
            continue

        try:
            data = load_npz(cal_npz)
            sigma0 = data["sigma0"]
            azimuth_time = data["azimuth_time"]
            range_time = data["range_time"]

            n_lines = sigma0.shape[0]
            burst_starts = np.array([0], dtype=np.int32)

            output_scene_dir.mkdir(parents=True, exist_ok=True)
            save_npz(
                output_npz,
                sigma0=sigma0,
                azimuth_time=azimuth_time,
                range_time=range_time,
                burst_starts=burst_starts,
            )
            logger.info(
                "%s %s %s: Pass-through shape=%s", scene_id, subswath, pol, sigma0.shape
            )
            results.append(str(output_npz.relative_to(PROJ_ROOT)))
            meta_records.append({
                "scene_id": scene_id,
                "subswath": subswath,
                "polarization": pol,
                "shape": list(sigma0.shape),
                "status": "ok",
            })

        except Exception as e:
            logger.error("Failed deburst for %s: %s", scene_id, e)
            meta_records.append({"scene_id": scene_id, "status": "error", "error": str(e)})

    # Save meta
    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, output_dir / "deburst_meta.json")
    logger.info("Deburst complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 04: Deburst")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
