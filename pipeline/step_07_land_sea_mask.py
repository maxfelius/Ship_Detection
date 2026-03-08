"""
Step 07 — Land/Sea Mask

Build lat/lon coordinate grids via GCP interpolation, then classify pixels as
sea (inside ROI, outside land) or land/out-of-area. Set non-sea pixels to NaN.

FALLBACK: If mask files (north_sea.gpkg, north_sea_land.gpkg) don't exist,
pass through all valid pixels with a warning (ocean-only fallback).
ROI bounding box is applied as a simple lat/lon filter.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml
from scipy.interpolate import griddata

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger, setup_logging
from pipeline.utils.io import save_json, load_json, load_npz, save_npz, save_npy
from pipeline.utils.metadata import get_annotation_xml

logger = get_logger("step_07")


def parse_gcps(annotation_xml: Path) -> tuple:
    """
    Parse GCPs from annotation XML.
    Returns (gcp_rows, gcp_cols, gcp_lats, gcp_lons) as numpy arrays.
    """
    tree = ET.parse(annotation_xml)
    root = tree.getroot()

    gcps = root.findall(".//geolocationGridPoint")
    if not gcps:
        raise ValueError("No geolocationGridPoint elements found")

    lines, pixels, lats, lons = [], [], [], []
    for gp in gcps:
        lines.append(float(gp.findtext("line", 0)))
        pixels.append(float(gp.findtext("pixel", 0)))
        lats.append(float(gp.findtext("latitude", 0)))
        lons.append(float(gp.findtext("longitude", 0)))

    return (
        np.array(lines, dtype=np.float64),
        np.array(pixels, dtype=np.float64),
        np.array(lats, dtype=np.float64),
        np.array(lons, dtype=np.float64),
    )


def build_coordinate_grids(n_lines: int, n_samples: int,
                            gcp_lines: np.ndarray, gcp_pixels: np.ndarray,
                            gcp_lats: np.ndarray, gcp_lons: np.ndarray) -> tuple:
    """
    Interpolate GCP lat/lon to every pixel in the image.
    Uses scipy griddata with linear interpolation.
    """
    # Normalise GCP lines to image row indices
    min_line = gcp_lines.min()
    norm_lines = gcp_lines - min_line

    # Clamp to image dimensions
    norm_lines = np.clip(norm_lines, 0, n_lines - 1)
    gcp_pixels_clipped = np.clip(gcp_pixels, 0, n_samples - 1)

    # Build full pixel grid
    row_grid, col_grid = np.mgrid[0:n_lines, 0:n_samples]
    out_pts = np.column_stack([row_grid.ravel(), col_grid.ravel()])
    gcp_pts = np.column_stack([norm_lines, gcp_pixels_clipped])

    logger.debug("Interpolating %d GCPs over %dx%d grid", len(gcp_pts), n_lines, n_samples)

    lat_grid = griddata(gcp_pts, gcp_lats, out_pts, method="linear").reshape(n_lines, n_samples)
    lon_grid = griddata(gcp_pts, gcp_lons, out_pts, method="linear").reshape(n_lines, n_samples)

    # Fill NaN borders with nearest interpolation
    nan_mask = np.isnan(lat_grid)
    if nan_mask.any():
        lat_fill = griddata(gcp_pts, gcp_lats, out_pts[nan_mask.ravel()], method="nearest")
        lon_fill = griddata(gcp_pts, gcp_lons, out_pts[nan_mask.ravel()], method="nearest")
        lat_grid[nan_mask] = lat_fill
        lon_grid[nan_mask] = lon_fill

    return lat_grid.astype(np.float32), lon_grid.astype(np.float32)


def build_sea_mask_roi_only(lat_grid: np.ndarray, lon_grid: np.ndarray,
                             roi: dict, valid_mask: np.ndarray) -> np.ndarray:
    """
    Simple sea mask: all pixels within the ROI bounding box AND valid.
    Used when vector mask files are not available.
    """
    in_roi = (
        (lon_grid >= roi["min_lon"]) & (lon_grid <= roi["max_lon"]) &
        (lat_grid >= roi["min_lat"]) & (lat_grid <= roi["max_lat"])
    )
    sea_mask = in_roi & valid_mask
    return sea_mask


def build_sea_mask_geopandas(lat_grid: np.ndarray, lon_grid: np.ndarray,
                              roi: dict, valid_mask: np.ndarray,
                              masks_dir: Path) -> np.ndarray:
    """
    Full sea mask using vector polygons (geopandas).
    Rasterizes North Sea polygon and land polygon onto the pixel grid.
    """
    try:
        import geopandas as gpd
        from shapely.geometry import MultiPoint

        north_sea_path = masks_dir / "north_sea.gpkg"
        land_path = masks_dir / "north_sea_land.gpkg"

        if not north_sea_path.exists() and not land_path.exists():
            raise FileNotFoundError("No mask files found")

        # Flatten coordinates for point-in-polygon test
        pts_lon = lon_grid.ravel()
        pts_lat = lat_grid.ravel()
        n = len(pts_lon)

        from shapely.geometry import Point
        from shapely.vectorized import contains

        sea_mask_flat = np.ones(n, dtype=bool)

        if north_sea_path.exists():
            ns_gdf = gpd.read_file(north_sea_path).to_crs("EPSG:4326")
            ns_union = ns_gdf.geometry.unary_union
            # Use vectorised contains (geopandas >= 0.10)
            from shapely.vectorized import contains as shp_contains
            in_ns = shp_contains(ns_union, pts_lon, pts_lat)
            sea_mask_flat &= in_ns

        if land_path.exists():
            land_gdf = gpd.read_file(land_path).to_crs("EPSG:4326")
            land_union = land_gdf.geometry.unary_union
            from shapely.vectorized import contains as shp_contains
            on_land = shp_contains(land_union, pts_lon, pts_lat)
            sea_mask_flat &= ~on_land

        sea_mask = sea_mask_flat.reshape(lat_grid.shape) & valid_mask
        return sea_mask

    except Exception as e:
        logger.warning("Vector mask failed (%s); falling back to ROI-only mask", e)
        return build_sea_mask_roi_only(lat_grid, lon_grid, roi, valid_mask)


def run(config: dict, scene_filter: str = None, force: bool = False) -> list:
    """Run step 07: land/sea mask."""
    processed_dir = PROJ_ROOT / config["paths"]["processed_dir"]
    valid_dir = processed_dir / "step_06_valid_mask"
    sel_dir = processed_dir / "step_01_burst_selection"
    masks_dir = PROJ_ROOT / config["paths"]["masks_dir"]
    output_dir = processed_dir / "step_07_land_sea_mask"
    roi = config["roi"]

    sel_files = sorted(sel_dir.glob("*_burst_selection.json"))
    if scene_filter:
        sel_files = [f for f in sel_files if scene_filter in f.name]

    logger.info("Land/sea mask for %d bursts", len(sel_files))
    results = []
    meta_records = []

    for sel_file in sel_files:
        entry = load_json(sel_file)
        scene_id = entry["scene_id"]
        subswath = entry["subswath"]
        pol = entry["polarization"]

        output_scene_dir = output_dir / scene_id
        output_npz = output_scene_dir / f"{scene_id}_{subswath}_{pol}_sea.npz"

        if output_npz.exists() and not force:
            logger.debug("Already exists: %s", output_npz)
            results.append(str(output_npz.relative_to(PROJ_ROOT)))
            continue

        valid_npz = valid_dir / scene_id / f"{scene_id}_{subswath}_{pol}_valid.npz"
        mask_npy = valid_dir / scene_id / f"{scene_id}_{subswath}_valid_mask.npy"

        if not valid_npz.exists():
            logger.error("Valid NPZ not found: %s", valid_npz)
            continue

        data = load_npz(valid_npz)
        sigma0 = data["sigma0"].copy().astype(np.float32)
        azimuth_time = data["azimuth_time"]
        range_time = data["range_time"]
        n_lines, n_samples = sigma0.shape

        # Load valid mask (or reconstruct from sigma0 NaN pattern)
        if mask_npy.exists():
            valid_mask = np.load(mask_npy)
        else:
            valid_mask = ~np.isnan(sigma0)

        # Get GCPs and build coordinate grids
        safe_dir = PROJ_ROOT / entry["safe_path"]
        ann_xml = get_annotation_xml(safe_dir)

        if ann_xml is None:
            logger.warning("%s: No annotation XML; using simple ROI mask", scene_id)
            # Create simple coordinate grid from burst_bbox
            bbox = entry.get("burst_bbox", [roi["min_lon"], roi["min_lat"],
                                            roi["max_lon"], roi["max_lat"]])
            lat_grid = np.linspace(bbox[3], bbox[1], n_lines).reshape(-1, 1) * np.ones((1, n_samples))
            lon_grid = np.linspace(bbox[0], bbox[2], n_samples).reshape(1, -1) * np.ones((n_lines, 1))
            lat_grid = lat_grid.astype(np.float32)
            lon_grid = lon_grid.astype(np.float32)
        else:
            try:
                gcp_lines, gcp_pixels, gcp_lats, gcp_lons = parse_gcps(ann_xml)
                lat_grid, lon_grid = build_coordinate_grids(
                    n_lines, n_samples, gcp_lines, gcp_pixels, gcp_lats, gcp_lons
                )
            except Exception as e:
                logger.warning("%s: GCP interpolation failed (%s); using bbox", scene_id, e)
                bbox = entry.get("burst_bbox", [roi["min_lon"], roi["min_lat"],
                                                roi["max_lon"], roi["max_lat"]])
                lat_grid = np.linspace(bbox[3], bbox[1], n_lines).reshape(-1, 1) * np.ones((1, n_samples))
                lon_grid = np.linspace(bbox[0], bbox[2], n_samples).reshape(1, -1) * np.ones((n_lines, 1))
                lat_grid = lat_grid.astype(np.float32)
                lon_grid = lon_grid.astype(np.float32)

        # Build sea mask
        have_vector_masks = (masks_dir / "north_sea.gpkg").exists() or \
                            (masks_dir / "north_sea_land.gpkg").exists()

        if have_vector_masks:
            sea_mask = build_sea_mask_geopandas(lat_grid, lon_grid, roi, valid_mask, masks_dir)
            mask_type = "vector"
        else:
            logger.warning(
                "%s: No vector mask files in %s; using ROI bounding box only",
                scene_id, masks_dir
            )
            sea_mask = build_sea_mask_roi_only(lat_grid, lon_grid, roi, valid_mask)
            mask_type = "roi_only"

        # Apply sea mask
        sigma0[~sea_mask] = np.nan

        sea_fraction = sea_mask.sum() / sea_mask.size
        logger.info(
            "%s %s %s: Sea pixels=%.1f%% (mask_type=%s)",
            scene_id, subswath, pol, sea_fraction * 100, mask_type
        )

        if sea_mask.sum() == 0:
            logger.warning(
                "%s %s %s: No sea pixels after masking! Check ROI vs burst coverage.",
                scene_id, subswath, pol
            )

        output_scene_dir.mkdir(parents=True, exist_ok=True)
        save_npz(output_npz, sigma0=sigma0, azimuth_time=azimuth_time, range_time=range_time)
        save_npy(output_scene_dir / f"{scene_id}_{subswath}_lat_grid.npy", lat_grid)
        save_npy(output_scene_dir / f"{scene_id}_{subswath}_lon_grid.npy", lon_grid)
        save_npy(output_scene_dir / f"{scene_id}_{subswath}_sea_mask.npy", sea_mask)

        results.append(str(output_npz.relative_to(PROJ_ROOT)))
        meta_records.append({
            "scene_id": scene_id,
            "subswath": subswath,
            "polarization": pol,
            "sea_fraction": float(sea_fraction),
            "mask_type": mask_type,
            "lat_range": [float(lat_grid.min()), float(lat_grid.max())],
            "lon_range": [float(lon_grid.min()), float(lon_grid.max())],
            "status": "ok",
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    save_json(meta_records, output_dir / "land_sea_meta.json")
    logger.info("Land/sea mask complete: %d/%d processed", len(results), len(sel_files))
    return results


if __name__ == "__main__":
    import argparse

    setup_logging()
    parser = argparse.ArgumentParser(description="Step 07: Land/sea mask")
    parser.add_argument("--config", default="config/pipeline_config.yaml")
    parser.add_argument("--scene", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    with open(PROJ_ROOT / args.config) as f:
        cfg = yaml.safe_load(f)
    run(cfg, scene_filter=args.scene, force=args.force)
