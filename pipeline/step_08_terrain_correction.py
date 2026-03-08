"""
Step 08 — Terrain Correction (Geocoding)

Reproject from slant-range geometry to geographic coordinates (WGS84 GeoTIFF).

FALLBACK implementation: Uses GCP interpolation (scipy griddata) to map from
lat/lon → sigma0 values. This is the same approach as the existing geocoding.py.
No DEM or orbit file required.

Input: sigma0 in slant-range + lat_grid + lon_grid from step 07.
Output: 1-band GeoTIFF (VV sigma0) geocoded to a regular lat/lon grid.
"""

import sys
from pathlib import Path

import numpy as np
import rasterio
import yaml
from scipy.interpolate import griddata
from scipy.ndimage import map_coordinates

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, load_npz, load_npy, save_geotiff
from pipeline.utils.metadata import get_annotation_xml

logger = get_logger("step_08")


def geocode_sigma0(sigma0: np.ndarray, lat_grid: np.ndarray, lon_grid: np.ndarray,
                   sea_mask: np.ndarray, roi: dict, output_spacing: float) -> tuple:
    """
    Geocode sigma0 from slant-range to regular lat/lon grid.

    Uses inverse mapping: for each output lat/lon, interpolate sigma0 from
    the slant-range coordinate system.

    Returns: (sigma0_geo, min_lon, min_lat, max_lon, max_lat)
    """
    # Determine output grid extent from actual data coverage
    valid = sea_mask & ~np.isnan(sigma0)
    if not valid.any():
        logger.warning("No valid sea pixels to geocode!")
        # Return empty grid
        out_lat = np.linspace(roi["max_lat"], roi["min_lat"], 10)
        out_lon = np.linspace(roi["min_lon"], roi["max_lon"], 10)
        return np.full((10, 10), np.nan, dtype=np.float32), \
               roi["min_lon"], roi["min_lat"], roi["max_lon"], roi["max_lat"]

    # Get actual extent of valid data
    valid_lats = lat_grid[valid]
    valid_lons = lon_grid[valid]

    # Clip to ROI
    data_min_lat = max(float(valid_lats.min()), roi["min_lat"])
    data_max_lat = min(float(valid_lats.max()), roi["max_lat"])
    data_min_lon = max(float(valid_lons.min()), roi["min_lon"])
    data_max_lon = min(float(valid_lons.max()), roi["max_lon"])

    if data_min_lat >= data_max_lat or data_min_lon >= data_max_lon:
        logger.warning("Data extent does not overlap ROI after clipping")
        return np.full((10, 10), np.nan, dtype=np.float32), \
               data_min_lon, data_min_lat, data_max_lon, data_max_lat

    # Define output grid
    out_lats = np.arange(data_max_lat, data_min_lat, -output_spacing)
    out_lons = np.arange(data_min_lon, data_max_lon, output_spacing)

    if len(out_lats) == 0 or len(out_lons) == 0:
        logger.warning("Output grid is empty (spacing too large or extent too small)")
        # Use at least a 2x2 grid
        out_lats = np.array([data_max_lat, data_min_lat])
        out_lons = np.array([data_min_lon, data_max_lon])

    out_height = len(out_lats)
    out_width = len(out_lons)

    logger.info(
        "Output grid: %dx%d (lat %.4f-%.4f, lon %.4f-%.4f)",
        out_height, out_width, data_min_lat, data_max_lat, data_min_lon, data_max_lon
    )

    out_lon_grid, out_lat_grid = np.meshgrid(out_lons, out_lats)
    out_pts = np.column_stack([out_lat_grid.ravel(), out_lon_grid.ravel()])

    # Input points: (lat, lon) pairs from valid pixels
    n_lines, n_samples = sigma0.shape
    row_idx, col_idx = np.where(valid)
    in_lats_valid = lat_grid[row_idx, col_idx]
    in_lons_valid = lon_grid[row_idx, col_idx]
    in_rows_valid = row_idx.astype(np.float64)
    in_cols_valid = col_idx.astype(np.float64)

    # Check for enough points
    if len(in_lats_valid) < 4:
        logger.warning("Too few valid pixels (%d) for interpolation", len(in_lats_valid))
        return np.full((out_height, out_width), np.nan, dtype=np.float32), \
               data_min_lon, data_min_lat, data_max_lon, data_max_lat

    # Subsample input pixels to reduce griddata memory usage
    # Use a regular grid subsample: every Nth pixel in row AND col
    max_gcp_points = 20000
    if len(in_lats_valid) > max_gcp_points:
        stride = int(np.ceil(len(in_lats_valid) / max_gcp_points))
        in_lats_valid = in_lats_valid[::stride]
        in_lons_valid = in_lons_valid[::stride]
        in_rows_valid = in_rows_valid[::stride]
        in_cols_valid = in_cols_valid[::stride]
        logger.debug(
            "Subsampled input pixels: %d points (stride=%d)",
            len(in_lats_valid), stride
        )

    logger.debug(
        "Interpolating %d valid input pixels to %dx%d output grid",
        len(in_lats_valid), out_height, out_width
    )

    # Inverse mapping: (lat, lon) → (row, col) in source image
    geo_pts = np.column_stack([in_lats_valid, in_lons_valid])

    in_rows_mapped = griddata(geo_pts, in_rows_valid, out_pts, method="linear").reshape(out_height, out_width)
    in_cols_mapped = griddata(geo_pts, in_cols_valid, out_pts, method="linear").reshape(out_height, out_width)

    # Pixels outside convex hull → NaN
    outside = np.isnan(in_rows_mapped) | np.isnan(in_cols_mapped)
    in_rows_mapped = np.where(outside, 0, in_rows_mapped).clip(0, n_lines - 1)
    in_cols_mapped = np.where(outside, 0, in_cols_mapped).clip(0, n_samples - 1)

    # Sample sigma0 at mapped positions
    sigma0_geo = map_coordinates(
        sigma0, [in_rows_mapped, in_cols_mapped], order=1, mode="constant", cval=np.nan
    ).astype(np.float32)
    sigma0_geo[outside] = np.nan

    # Also NaN where sigma0 was NaN or <= 0
    sigma0_geo = np.where(sigma0_geo > 0, sigma0_geo, np.nan)

    return sigma0_geo, data_min_lon, data_min_lat, data_max_lon, data_max_lat


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 08: terrain correction / geocoding."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    sea_dir = processed_dir / "step_07_land_sea_mask"
    sel_dir = processed_dir / "step_01_burst_selection"
    output_dir = processed_dir / "step_08_terrain_correction"
    roi = config["roi"]
    output_spacing = config.get("terrain_correction", {}).get("output_spacing", 0.0001)

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Terrain correction for %d bursts", len(sel_files))
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_scene_dir = output_dir / scene_id
        output_tif = output_scene_dir / f"{scene_id}_{subswath}_sigma0_geocoded.tif"

        if output_tif.exists() and not force:
            logger.debug("Already exists: %s", output_tif)
            results.append(str(output_tif.relative_to(PROJ_ROOT)))
            continue

        sea_npz = sea_dir / scene_id / f"{scene_id}_{subswath}_{pol}_sea.npz"
        lat_npy = sea_dir / scene_id / f"{scene_id}_{subswath}_lat_grid.npy"
        lon_npy = sea_dir / scene_id / f"{scene_id}_{subswath}_lon_grid.npy"
        sea_mask_npy = sea_dir / scene_id / f"{scene_id}_{subswath}_sea_mask.npy"

        if not sea_npz.exists():
            logger.error("Sea NPZ not found: %s", sea_npz)
            continue

        data = load_npz(sea_npz)
        sigma0 = data["sigma0"].astype(np.float32)

        if lat_npy.exists() and lon_npy.exists():
            lat_grid = load_npy(lat_npy).astype(np.float32)
            lon_grid = load_npy(lon_npy).astype(np.float32)
        else:
            logger.warning("%s: No lat/lon grids; using burst bbox", scene_id)
            bbox = entry.get("burst_bbox", [roi["min_lon"], roi["min_lat"],
                                            roi["max_lon"], roi["max_lat"]])
            n_lines, n_samples = sigma0.shape
            lat_grid = np.linspace(bbox[3], bbox[1], n_lines).reshape(-1, 1) * np.ones((1, n_samples))
            lon_grid = np.linspace(bbox[0], bbox[2], n_samples).reshape(1, -1) * np.ones((n_lines, 1))
            lat_grid = lat_grid.astype(np.float32)
            lon_grid = lon_grid.astype(np.float32)

        if sea_mask_npy.exists():
            sea_mask = load_npy(sea_mask_npy)
        else:
            sea_mask = ~np.isnan(sigma0)

        try:
            sigma0_geo, min_lon, min_lat, max_lon, max_lat = geocode_sigma0(
                sigma0, lat_grid, lon_grid, sea_mask, roi, float(output_spacing)
            )
        except Exception as e:
            logger.error("Geocoding failed for %s: %s", scene_id, e)
            meta_records.append({"scene_id": scene_id, "status": "error", "error": str(e)})
            continue

        logger.info(
            "%s %s %s: Geocoded shape=%s, valid=%.1f%%",
            scene_id, subswath, pol,
            sigma0_geo.shape,
            100.0 * float(np.isfinite(sigma0_geo).sum()) / sigma0_geo.size
        )

        output_scene_dir.mkdir(parents=True, exist_ok=True)

        # Write GeoTIFF
        try:
            from rasterio.crs import CRS
            from rasterio.transform import from_bounds

            height, width = sigma0_geo.shape
            transform = from_bounds(min_lon, min_lat, max_lon, max_lat, width, height)

            with rasterio.open(
                output_tif,
                "w",
                driver="GTiff",
                height=height,
                width=width,
                count=1,
                dtype=np.float32,
                crs=CRS.from_epsg(4326),
                transform=transform,
                compress="LZW",
                nodata=float("nan"),
            ) as dst:
                dst.write(sigma0_geo, 1)
                dst.update_tags(
                    scene_id=scene_id,
                    subswath=subswath,
                    polarization=pol,
                    acquisition_datetime=entry.get("acquisition_datetime", ""),
                    pipeline_step="08_terrain_correction",
                )
        except Exception as e:
            logger.error("Failed to write GeoTIFF for %s: %s", scene_id, e)
            meta_records.append({"scene_id": scene_id, "status": "error", "error": str(e)})
            continue

        logger.info("Saved GeoTIFF: %s", output_tif)
        results.append(str(output_tif.relative_to(PROJ_ROOT)))
        meta_records.append({
            "scene_id": scene_id,
            "subswath": subswath,
            "polarization": pol,
            "output_shape": list(sigma0_geo.shape),
            "bbox": [min_lon, min_lat, max_lon, max_lat],
            "output_spacing": float(output_spacing),
            "status": "ok",
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, output_dir / "terrain_correction_meta.json")
    logger.info("Terrain correction complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 08: Terrain correction")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
