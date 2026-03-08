"""
Step 12 — Align (Reproject + Common Grid → VRT)

Ensure all input scenes in a mosaic group share the same CRS and pixel spacing,
snapped to a common pixel grid. Produces a GDAL VRT per group.

Input:  data/processed/step_10_mosaic_inventory/mosaic_inventory.json
Output: data/processed/step_12_align/{mosaic_id}/
"""

import math
import sys
from pathlib import Path

import numpy as np
import rasterio
import rasterio.warp
import yaml
from rasterio.crs import CRS
from rasterio.transform import from_origin

PROJ_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ_ROOT))

from pipeline.utils.logging_config import get_logger
from pipeline.utils.io import save_json, load_json

logger = get_logger("step_12")

STEP_DIR = "step_12_align"


def _snap_origin(val: float, spacing: float) -> float:
    """Snap a coordinate to the nearest grid origin below val."""
    return math.floor(val / spacing) * spacing


def _already_aligned(src_bounds, src_crs, tgt_crs_str: str, spacing: float) -> bool:
    """Return True if the scene CRS and resolution match the target grid."""
    if str(src_crs) != tgt_crs_str:
        return False
    west = src_bounds.left
    south = src_bounds.bottom
    if abs(west % spacing) > 1e-9 and abs(west % spacing - spacing) > 1e-9:
        return False
    if abs(south % spacing) > 1e-9 and abs(south % spacing - spacing) > 1e-9:
        return False
    return True


def _reproject_scene(
    src_path: Path,
    dst_path: Path,
    tgt_crs: CRS,
    spacing: float,
    nodata: float,
) -> dict:
    """Reproject a scene to the target CRS and pixel spacing."""
    with rasterio.open(src_path) as src:
        left, bottom, right, top = rasterio.warp.transform_bounds(
            src.crs, tgt_crs, *src.bounds
        )

        # Snap to grid
        left_snap = _snap_origin(left, spacing)
        bottom_snap = _snap_origin(bottom, spacing)
        right_snap = math.ceil(right / spacing) * spacing
        top_snap = math.ceil(top / spacing) * spacing

        out_width = max(1, round((right_snap - left_snap) / spacing))
        out_height = max(1, round((top_snap - bottom_snap) / spacing))
        out_transform = from_origin(left_snap, top_snap, spacing, spacing)

        kwargs = src.meta.copy()
        kwargs.update(
            {
                "crs": tgt_crs,
                "transform": out_transform,
                "width": out_width,
                "height": out_height,
                "nodata": nodata,
                "dtype": "float32",
            }
        )

        dst_path.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(dst_path, "w", **kwargs) as dst:
            for band_idx in range(1, src.count + 1):
                rasterio.warp.reproject(
                    source=rasterio.band(src, band_idx),
                    destination=rasterio.band(dst, band_idx),
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=out_transform,
                    dst_crs=tgt_crs,
                    resampling=rasterio.warp.Resampling.bilinear,
                    src_nodata=src.nodata,
                    dst_nodata=nodata,
                )

    with rasterio.open(dst_path) as ds:
        b = ds.bounds
        return {
            "width": ds.width,
            "height": ds.height,
            "bounds": [b.left, b.bottom, b.right, b.top],
        }


def _build_vrt(
    vrt_path: Path,
    aligned_paths: list,
    combined_bounds: list,
    spacing: float,
    nodata: float,
    crs_wkt: str,
) -> None:
    """Construct a GDAL VRT XML file manually referencing all aligned scenes."""
    west, south, east, north = combined_bounds

    # Snap combined extent to grid
    left_snap = _snap_origin(west, spacing)
    bottom_snap = _snap_origin(south, spacing)
    right_snap = math.ceil(east / spacing) * spacing
    top_snap = math.ceil(north / spacing) * spacing

    total_width = max(1, round((right_snap - left_snap) / spacing))
    total_height = max(1, round((top_snap - bottom_snap) / spacing))

    # GeoTransform: (xmin, xres, 0, ymax, 0, -yres)
    gt_str = f"{left_snap:.10f},{spacing:.10f},0,{top_snap:.10f},0,{-spacing:.10f}"

    # Build VRTRasterBand sources
    sources_xml = ""
    for aligned_path in aligned_paths:
        with rasterio.open(aligned_path) as ds:
            b = ds.bounds
            src_width = ds.width
            src_height = ds.height
            dst_xoff = round((b.left - left_snap) / spacing)
            dst_yoff = round((top_snap - b.top) / spacing)

        sources_xml += f"""
    <ComplexSource>
      <SourceFilename relativeToVRT="0">{aligned_path.resolve()}</SourceFilename>
      <SourceBand>1</SourceBand>
      <SourceProperties RasterXSize="{src_width}" RasterYSize="{src_height}" DataType="Float32"/>
      <SrcRect xOff="0" yOff="0" xSize="{src_width}" ySize="{src_height}"/>
      <DstRect xOff="{dst_xoff}" yOff="{dst_yoff}" xSize="{src_width}" ySize="{src_height}"/>
      <NODATA>{nodata}</NODATA>
    </ComplexSource>"""

    vrt_xml = f"""<VRTDataset rasterXSize="{total_width}" rasterYSize="{total_height}">
  <SRS>{crs_wkt}</SRS>
  <GeoTransform>{gt_str}</GeoTransform>
  <VRTRasterBand dataType="Float32" band="1">
    <NoDataValue>{nodata}</NoDataValue>{sources_xml}
  </VRTRasterBand>
</VRTDataset>
"""
    vrt_path.parent.mkdir(parents=True, exist_ok=True)
    vrt_path.write_text(vrt_xml)
    logger.debug("Written VRT: %s (%dx%d)", vrt_path.name, total_width, total_height)


def run(config: dict, scene_filter: str | None = None, force: bool = False) -> list:
    """
    Reproject and snap all scenes to a common grid, then write a VRT per group.

    Input:  data/processed/step_10_mosaic_inventory/
    Output: data/processed/step_12_align/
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

    inventory_path = in_dir / "mosaic_inventory.json"
    if not inventory_path.exists():
        logger.error("Inventory not found: %s — run step 10 first", inventory_path)
        return []

    inventory = load_json(inventory_path)
    groups = inventory.get("mosaic_groups", [])

    tgt_crs_str = mcfg.get("output", {}).get("crs", "EPSG:4326")
    spacing = float(mcfg.get("output", {}).get("pixel_spacing", 0.0001))
    nodata = float(mcfg.get("output", {}).get("nodata", -9999.0))
    tgt_crs = CRS.from_string(tgt_crs_str)
    crs_wkt = tgt_crs.to_wkt()

    logger.info(
        "Aligning %d mosaic group(s) → CRS=%s, spacing=%.6f",
        len(groups), tgt_crs_str, spacing,
    )

    results = []

    for group in groups:
        mosaic_id = group["mosaic_id"]

        if scene_filter and scene_filter not in mosaic_id:
            logger.debug("Skipping group %s (no match for filter '%s')", mosaic_id, scene_filter)
            continue

        group_dir = out_dir / mosaic_id
        align_meta_path = group_dir / "align_meta.json"
        vrt_path = group_dir / f"{mosaic_id}.vrt"

        if align_meta_path.exists() and vrt_path.exists() and not force:
            logger.info("Skipping %s (already aligned)", mosaic_id)
            results.append(str(vrt_path))
            continue

        group_dir.mkdir(parents=True, exist_ok=True)
        scenes = group["scenes"]
        combined = group["combined_bounds"]
        logger.info("  Aligning %s: %d scene(s)", mosaic_id, len(scenes))

        input_scene_records = []
        aligned_paths = []

        for scene in scenes:
            tif_path = proj_root / scene["tif_path"]
            if not tif_path.exists():
                logger.warning("  Scene file missing: %s", tif_path)
                continue

            aligned_stem = tif_path.stem + "_aligned.tif"
            aligned_path = group_dir / aligned_stem

            with rasterio.open(tif_path) as src:
                src_bounds = src.bounds
                src_crs = src.crs

            needs_reproject = not _already_aligned(src_bounds, src_crs, tgt_crs_str, spacing)

            if needs_reproject:
                logger.info("  Reprojecting %s ...", tif_path.name)
                if aligned_path.exists() and not force:
                    logger.debug("  Aligned file exists: %s", aligned_path.name)
                else:
                    _reproject_scene(tif_path, aligned_path, tgt_crs, spacing, nodata)
                    logger.info("  Saved aligned: %s", aligned_path.name)
                input_scene_records.append(
                    {
                        "original": str(tif_path.relative_to(proj_root)),
                        "aligned": str(aligned_path.relative_to(proj_root)),
                        "reprojected": True,
                    }
                )
                aligned_paths.append(aligned_path)
            else:
                logger.debug("  Already aligned: %s", tif_path.name)
                input_scene_records.append(
                    {
                        "original": str(tif_path.relative_to(proj_root)),
                        "aligned": str(tif_path.relative_to(proj_root)),
                        "reprojected": False,
                    }
                )
                aligned_paths.append(tif_path)

        if not aligned_paths:
            logger.warning("  No aligned paths for %s — skipping VRT", mosaic_id)
            continue

        # Compute output grid shape
        left_snap = _snap_origin(combined[0], spacing)
        bottom_snap = _snap_origin(combined[1], spacing)
        right_snap = math.ceil(combined[2] / spacing) * spacing
        top_snap = math.ceil(combined[3] / spacing) * spacing
        total_width = max(1, round((right_snap - left_snap) / spacing))
        total_height = max(1, round((top_snap - bottom_snap) / spacing))

        # Build VRT
        _build_vrt(vrt_path, aligned_paths, combined, spacing, nodata, crs_wkt)

        # Write align_meta.json
        align_meta = {
            "mosaic_id": mosaic_id,
            "output_crs": tgt_crs_str,
            "pixel_spacing": spacing,
            "grid_origin": [left_snap, top_snap],
            "output_shape": [total_height, total_width],
            "input_scenes": input_scene_records,
            "vrt_path": str(vrt_path.relative_to(proj_root)),
            "aligned_tif_paths": [str(p.relative_to(proj_root)) for p in aligned_paths],
        }
        save_json(align_meta, align_meta_path)
        logger.info(
            "  %s: VRT written, grid=%dx%d", mosaic_id, total_width, total_height
        )
        results.append(str(vrt_path))

    return results
