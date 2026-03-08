"""
SAR Ship Detection Pipeline Orchestrator

Runs all 10 steps (00–09) in sequence for one or more scenes.

Usage:
    python pipeline/run_pipeline.py                         # all scenes
    python pipeline/run_pipeline.py --scene S1C_SLC_...    # single scene
    python pipeline/run_pipeline.py --from-step 5           # resume from step 05
    python pipeline/run_pipeline.py --steps 3,4,5           # run specific steps
    python pipeline/run_pipeline.py --force                 # rerun even if output exists
"""

import argparse
import sys
import time
import traceback
from pathlib import Path

import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import setup_logging, get_logger

logger = get_logger("orchestrator")

STEPS = [
    ("00", "step_00_inventory",          "Scan downloads → manifest"),
    ("01", "step_01_burst_selection",    "Select bursts covering ROI"),
    ("02", "step_02_orbit",              "Orbit file check"),
    ("03", "step_03_calibration",        "Calibrate → sigma0"),
    ("04", "step_04_deburst",            "Deburst (pass-through)"),
    ("05", "step_05_thermal_noise",      "Thermal noise removal"),
    ("06", "step_06_valid_mask",         "Valid pixel mask"),
    ("07", "step_07_land_sea_mask",      "Land/sea mask"),
    ("08", "step_08_terrain_correction", "Terrain correction → GeoTIFF"),
    ("09", "step_09_to_db",              "Convert to dB → final output"),
    ("10", "step_10_mosaic_inventory",   "Mosaic inventory"),
    ("11", "step_11_footprint_analysis", "Footprint analysis"),
    ("12", "step_12_align",              "Align to common grid → VRT"),
    ("13", "step_13_mosaic",             "Merge scenes → COG mosaic"),
    ("14", "step_14_qa",                 "Quality assessment"),
    ("15", "step_15_tile",               "Chip mosaic → ML tiles"),
]


def load_config(config_path: Path) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def import_step(module_name: str):
    """Import a pipeline step module dynamically."""
    import importlib
    mod = importlib.import_module(f"pipeline.{module_name}")
    return mod


def run_step(step_num: str, module_name: str, description: str,
             config: dict, scene_filter: str, force: bool) -> bool:
    """Run a single pipeline step. Returns True on success."""
    logger.info(
        "=" * 60,
    )
    logger.info("STEP %s: %s", step_num, description)
    logger.info("=" * 60)

    t0 = time.time()
    try:
        mod = import_step(module_name)
        result = mod.run(config, scene_filter=scene_filter, force=force)
        elapsed = time.time() - t0
        if result is not None:
            n = len(result) if isinstance(result, (list, dict)) else 1
            logger.info("Step %s completed in %.1fs — %d output(s)", step_num, elapsed, n)
        else:
            logger.info("Step %s completed in %.1fs", step_num, elapsed)
        return True
    except Exception as e:
        elapsed = time.time() - t0
        logger.error("Step %s FAILED after %.1fs: %s", step_num, elapsed, e)
        logger.error(traceback.format_exc())
        return False


def main():
    parser = argparse.ArgumentParser(
        description="SAR Ship Detection Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--scene",
        default=None,
        help="Process only scenes matching this string (partial match on scene ID)",
    )
    parser.add_argument(
        "--from-step",
        type=int,
        default=0,
        dest="from_step",
        help="Resume pipeline from this step number (0–9)",
    )
    parser.add_argument(
        "--steps",
        default=None,
        help="Run only specific steps, e.g. '3,4,5'",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rerun steps even if output already exists",
    )
    parser.add_argument(
        "--config",
        default="config/pipeline_config.yaml",
        help="Path to config file (default: config/pipeline_config.yaml)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        dest="log_level",
    )
    args = parser.parse_args()

    setup_logging(level=args.log_level)

    config_path = PROJ_ROOT / args.config
    if not config_path.exists():
        logger.error("Config file not found: %s", config_path)
        sys.exit(1)

    config = load_config(config_path)
    logger.info("Loaded config from %s", config_path)

    if args.scene:
        logger.info("Filtering to scenes matching: %s", args.scene)

    # Determine which steps to run
    if args.steps:
        step_nums = set(s.strip().zfill(2) for s in args.steps.split(","))
        steps_to_run = [s for s in STEPS if s[0] in step_nums]
    else:
        steps_to_run = [s for s in STEPS if int(s[0]) >= args.from_step]

    if not steps_to_run:
        logger.warning("No steps to run (check --from-step or --steps arguments)")
        return

    logger.info(
        "Running %d step(s): %s",
        len(steps_to_run),
        ", ".join(f"Step {s[0]}" for s in steps_to_run),
    )

    # Run steps
    total_t0 = time.time()
    failed_steps = []

    for step_num, module_name, description in steps_to_run:
        success = run_step(
            step_num=step_num,
            module_name=module_name,
            description=description,
            config=config,
            scene_filter=args.scene,
            force=args.force,
        )
        if not success:
            failed_steps.append(step_num)
            logger.warning("Step %s failed; continuing with next step...", step_num)

    total_elapsed = time.time() - total_t0
    logger.info("=" * 60)
    logger.info(
        "Pipeline complete in %.1fs | %d/%d steps succeeded",
        total_elapsed,
        len(steps_to_run) - len(failed_steps),
        len(steps_to_run),
    )

    if failed_steps:
        logger.error("Failed steps: %s", ", ".join(failed_steps))
        sys.exit(1)
    else:
        logger.info("All steps completed successfully!")

        # List final outputs
        final_dir = PROJ_ROOT / config["paths"]["processed_dir"] / "step_09_final"
        if final_dir.exists():
            tifs = sorted(final_dir.glob("*.tif"))
            if tifs:
                logger.info("Final output GeoTIFFs:")
                for tif in tifs:
                    logger.info("  %s", tif)
            else:
                logger.warning("No .tif files found in %s", final_dir)


if __name__ == "__main__":
    main()
