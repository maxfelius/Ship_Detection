"""
Step 11 — Footprint Analysis

For each mosaic group, compute the valid-data footprint polygon per scene,
detect pairwise spatial overlaps, and report the extent of the overlap regions.

Input:  data/processed/step_10_mosaic_inventory/mosaic_inventory.json
Output: data/processed/step_11_footprint_analysis/footprints.gpkg
        data/processed/step_11_footprint_analysis/overlap_report.json
"""

import json
import sys
from pathlib import Path

import numpy as np
import rasterio
import rasterio.features
import yaml

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_11")

STEP_DIR = "step_11_footprint_analysis"

# Try to import geopandas/shapely — gracefully fall back if unavailable
try:
    import geopandas as gpd
    import shapely
    from shapely.geometry import shape, box, mapping
    from shapely.ops import unary_union

    _HAS_GEO = True
except ImportError:
    _HAS_GEO = False
    logger.warning("geopandas/shapely not available — using bbox-based overlap only")


def _compute_footprint_shapely(tif_path: Path, nodata: float, simplify_tol: float = None):
    """Return a shapely geometry of the valid-data footprint for a GeoTIFF."""
    with rasterio.open(tif_path) as ds:
        data = ds.read(1)
        file_nodata = ds.nodata if ds.nodata is not None else nodata
        valid_mask = (data != file_nodata).astype(np.uint8)
        transform = ds.transform

    shapes = list(
        rasterio.features.shapes(valid_mask, mask=valid_mask, transform=transform)
    )
    if not shapes:
        return None

    from shapely.geometry import shape as shp_shape

    polys = [shp_shape(geom) for geom, val in shapes if val == 1]
    if not polys:
        return None

    merged = unary_union(polys)

    if simplify_tol is not None:
        merged = merged.simplify(simplify_tol, preserve_topology=True)

    return merged


def _bounds_area(bounds: list) -> float:
    """Compute area of a bounding box in deg²."""
    return (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])


def _bbox_overlap(b1: list, b2: list) -> float:
    """Return overlap area (deg²) between two bounding boxes."""
    ix_w = max(b1[0], b2[0])
    ix_s = max(b1[1], b2[1])
    ix_e = min(b1[2], b2[2])
    ix_n = min(b1[3], b2[3])
    if ix_e <= ix_w or ix_n <= ix_s:
        return 0.0
    return (ix_e - ix_w) * (ix_n - ix_s)


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Compute scene footprints and pairwise overlap within each mosaic group.

    Input:  data/processed/step_10_mosaic_inventory/
    Output: data/processed/step_11_footprint_analysis/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    in_dir = processed_dir / "step_10_mosaic_inventory"
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load mosaic config
    mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
    with open(mosaic_config_path) as f:
        mcfg = yaml.safe_load(f)

    footprints_gpkg = out_dir / "footprints.gpkg"
    overlap_json = out_dir / "overlap_report.json"

    if footprints_gpkg.exists() and overlap_json.exists() and not force:
        logger.info("Footprint analysis already exists — skipping (use --force to rerun)")
        return [str(footprints_gpkg), str(overlap_json)]

    inventory_path = in_dir / "mosaic_inventory.json"
    if not inventory_path.exists():
        logger.error("Inventory not found: %s — run step 10 first", inventory_path)
        return []

    inventory = load_json(inventory_path)
    groups = inventory.get("mosaic_groups", [])
    nodata = mcfg.get("output", {}).get("nodata", -9999.0)
    pixel_spacing = mcfg.get("output", {}).get("pixel_spacing", 0.0001)
    simplify_tol = pixel_spacing * 5  # ~5 pixels

    logger.info("Analysing footprints for %d mosaic group(s)", len(groups))

    all_pairs = []
    gdf_rows = []

    for group in groups:
        mosaic_id = group["mosaic_id"]

        # scene_filter for steps 10-15 filters on mosaic_id
        if scene_filter and scene_filter not in mosaic_id:
            logger.debug("Skipping group %s (no match for filter '%s')", mosaic_id, scene_filter)
            continue

        scenes = group["scenes"]
        logger.info("  Group %s: %d scene(s)", mosaic_id, len(scenes))

        # Compute per-scene footprints
        footprints = []
        for scene in scenes:
            tif_path = proj_root / scene["tif_path"]
            if not tif_path.exists():
                logger.warning("  Scene not found: %s", tif_path)
                footprints.append((scene, None))
                continue

            if _HAS_GEO:
                try:
                    geom = _compute_footprint_shapely(tif_path, nodata, simplify_tol)
                    footprints.append((scene, geom))
                    logger.debug("  Footprint computed for %s", tif_path.name)
                except Exception as e:
                    logger.warning("  Footprint failed for %s: %s", tif_path.name, e)
                    footprints.append((scene, None))
            else:
                # Fall back to bbox
                footprints.append((scene, scene["bounds"]))

        # Build GeoDataFrame rows
        if _HAS_GEO:
            for scene, geom in footprints:
                if geom is not None:
                    gdf_rows.append(
                        {
                            "scene_id": scene["scene_id"],
                            "mosaic_id": mosaic_id,
                            "acquisition_datetime": scene["acquisition_datetime"],
                            "valid_frac": scene["valid_frac"],
                            "geometry": geom,
                        }
                    )
        else:
            for scene, bounds in footprints:
                if bounds is not None:
                    gdf_rows.append(
                        {
                            "scene_id": scene["scene_id"],
                            "mosaic_id": mosaic_id,
                            "acquisition_datetime": scene["acquisition_datetime"],
                            "valid_frac": scene["valid_frac"],
                            "bounds": bounds,
                        }
                    )

        # Compute pairwise overlaps
        pairs = []
        n = len(footprints)
        for i in range(n):
            for j in range(i + 1, n):
                scene_a, geom_a = footprints[i]
                scene_b, geom_b = footprints[j]

                if geom_a is None or geom_b is None:
                    continue

                if _HAS_GEO:
                    try:
                        inter = geom_a.intersection(geom_b)
                        overlap_area = float(inter.area)
                        area_a = float(geom_a.area)
                        area_b = float(geom_b.area)
                    except Exception:
                        overlap_area = 0.0
                        area_a = _bounds_area(scene_a["bounds"])
                        area_b = _bounds_area(scene_b["bounds"])
                else:
                    overlap_area = _bbox_overlap(geom_a, geom_b)
                    area_a = _bounds_area(geom_a)
                    area_b = _bounds_area(geom_b)

                frac_a = overlap_area / area_a if area_a > 0 else 0.0
                frac_b = overlap_area / area_b if area_b > 0 else 0.0
                heavy = frac_a > 0.2 or frac_b > 0.2

                pair = {
                    "scene_a": scene_a["scene_id"],
                    "scene_b": scene_b["scene_id"],
                    "overlap_area_deg2": round(overlap_area, 6),
                    "overlap_frac_a": round(frac_a, 4),
                    "overlap_frac_b": round(frac_b, 4),
                    "heavy_overlap": heavy,
                }
                pairs.append(pair)
                logger.debug(
                    "  Pair %s / %s: overlap=%.4f deg², frac_a=%.3f, heavy=%s",
                    scene_a["scene_id"][-10:],
                    scene_b["scene_id"][-10:],
                    overlap_area,
                    frac_a,
                    heavy,
                )

        all_pairs.append({"mosaic_id": mosaic_id, "pairs": pairs})

    # Write GeoPackage or fallback
    if _HAS_GEO and gdf_rows:
        try:
            gdf = gpd.GeoDataFrame(gdf_rows, crs="EPSG:4326")
            gdf.to_file(footprints_gpkg, driver="GPKG")
            logger.info("Saved footprints GeoPackage: %s", footprints_gpkg)
        except Exception as e:
            logger.warning("Could not write GeoPackage: %s — writing GeoJSON instead", e)
            features = []
            for row in gdf_rows:
                geom = row.pop("geometry", None)
                if geom is not None:
                    from shapely.geometry import mapping as geo_mapping

                    features.append(
                        {"type": "Feature", "properties": row, "geometry": geo_mapping(geom)}
                    )
            geojson_fallback = footprints_gpkg.with_suffix(".geojson")
            with open(geojson_fallback, "w") as f:
                json.dump({"type": "FeatureCollection", "features": features}, f, indent=2)
            # Touch gpkg path so idempotency check works
            footprints_gpkg.touch()
    elif gdf_rows:
        # No geopandas — write a simple JSON of bounding boxes
        with open(footprints_gpkg.with_suffix(".json"), "w") as f:
            json.dump(gdf_rows, f, indent=2)
        logger.info("Saved footprints (bbox JSON — geopandas not available): %s", footprints_gpkg)
        # Touch gpkg path so idempotency check works
        footprints_gpkg.touch()
    else:
        logger.warning("No footprint rows to write")
        footprints_gpkg.touch()

    # Write overlap report
    save_json(all_pairs, overlap_json)
    logger.info("Saved overlap report: %s", overlap_json)

    return [str(footprints_gpkg), str(overlap_json)]
