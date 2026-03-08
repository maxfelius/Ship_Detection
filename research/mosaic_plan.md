# Mosaic Pipeline — Implementation Plan

## Overview

This document specifies the folder structure, file layout, and exact inputs/outputs for the 6-step mosaic pipeline. It consumes the analysis-ready GeoTIFFs from `step_09_final/` of `pipeline_plan.md` and produces Cloud-Optimized GeoTIFF (COG) mosaics and ML-ready image chips.

The mosaic pipeline lives in `mosaic/` and follows the same conventions as `pipeline/`: one file per step, config-driven, idempotent, with a single orchestrator.

---

## Project Folder Structure (additions to existing layout)

```
ship_detection/
│
├── config/
│   ├── pipeline_config.yaml              ← existing (unchanged)
│   └── mosaic_config.yaml                ← NEW: all mosaic parameters
│
├── mosaic/                               ← NEW top-level module
│   ├── __init__.py
│   ├── run_mosaic.py                     ← orchestrator: runs steps 10–15 in sequence
│   ├── utils/                            ← reuses pipeline/utils/ where possible
│   │   ├── __init__.py
│   │   └── cog.py                        ← Cloud-Optimized GeoTIFF write helper
│   │
│   ├── step_10_mosaic_inventory.py       ← scan step_09 outputs, group by date/track
│   ├── step_11_footprint_analysis.py     ← compute valid-data footprints, find overlaps
│   ├── step_12_align.py                  ← reproject + snap to common pixel grid → VRT
│   ├── step_13_mosaic.py                 ← merge overlapping scenes → COG per group
│   ├── step_14_qa.py                     ← gap detection, statistics, seam inspection
│   └── step_15_tile.py                   ← chip mosaic into ML-ready 640×640 tiles
│
└── data/
    └── processed/
        ├── step_09_final/                ← INPUT (read-only from here on)
        │   ├── S1A_IW_SLC__..._IW2_sigma0_dB.tif
        │   └── ...
        │
        ├── step_10_mosaic_inventory/     ← NEW
        ├── step_11_footprint_analysis/   ← NEW
        ├── step_12_align/                ← NEW
        ├── step_13_mosaic/               ← NEW
        ├── step_14_qa/                   ← NEW
        └── step_15_tiles/                ← NEW (final ML-ready chips)
```

---

## Config File

`config/mosaic_config.yaml`:

```yaml
paths:
  step09_dir:    "data/processed/step_09_final"
  processed_dir: "data/processed"
  masks_dir:     "data/masks"

grouping:
  strategy: "daily"          # "daily" | "weekly" | "monthly" | "orbit_pass"
                             # daily: all scenes with the same UTC date in one mosaic
                             # orbit_pass: one mosaic per relative orbit number

overlap:
  resolution_strategy: "latest"   # "latest" | "mean" | "median" | "max"
                                   # latest: most recent acquisition wins
                                   # max: brightest pixel (useful for ship detection)
                                   # mean/median: temporal composites

output:
  crs:             "EPSG:4326"
  pixel_spacing:   0.0001          # degrees (~10 m at mid-latitudes)
  nodata:          -9999.0
  dtype:           "float32"
  compress:        "deflate"       # "deflate" | "lzw" | "zstd"
  cog_blocksize:   512             # internal tile size for COG
  overviews:       [2, 4, 8, 16, 32]

tiling:
  chip_size:       640             # pixels (matches YOLO input)
  stride:          512             # overlap = chip_size - stride = 128 px
  min_valid_frac:  0.5             # skip chips with < 50% valid (non-NaN) pixels
  min_sea_frac:    0.3             # skip chips with < 30% sea pixels
  output_format:   "tif"          # "tif" | "png" (png loses float precision)
  save_empty_label: true           # write empty .txt label files for YOLO
```

---

## Step-by-Step Specification

---

### Step 10 — Mosaic Inventory
**File**: `mosaic/step_10_mosaic_inventory.py`

**Purpose**: Scan all GeoTIFFs in `step_09_final/`, parse scene metadata from filenames, read each file's spatial extent and validity, and group them into mosaic batches according to the configured `grouping.strategy`.

**Input**:
```
data/processed/step_09_final/
    S1A_IW_SLC__1SDV_20240615T101234_*_IW2_sigma0_dB.tif
    S1A_IW_SLC__1SDV_20240615T101234_*_IW3_sigma0_dB.tif
    S1A_IW_SLC__1SDV_20240620T101234_*_IW2_sigma0_dB.tif
    ...

config/mosaic_config.yaml                 ← grouping.strategy
```

**Processing**:
- Glob all `*_sigma0_dB.tif` files in `step_09_final/`
- For each file:
  - Parse `scene_id`, `subswath`, `acquisition_datetime` from filename
  - Open with rasterio: read CRS, bounds (west, south, east, north), band count, nodata
  - Compute valid pixel fraction: `(data != nodata).mean()`
  - Skip files with valid fraction < 1% (effectively empty)
- Group files by strategy:
  - `daily`: group by `acquisition_datetime.date()`
  - `orbit_pass`: group by relative orbit number parsed from scene ID
  - `weekly` / `monthly`: group by ISO week / month
- Assign a `mosaic_id` to each group: e.g. `mosaic_20240615`, `mosaic_orbit_054`
- Write one inventory JSON + one GeoJSON of scene footprints

**Output**:
```
data/processed/step_10_mosaic_inventory/
    mosaic_inventory.json              ← all groups + member files
    scene_footprints.geojson           ← polygon per scene for visual inspection
```

**mosaic_inventory.json schema**:
```json
{
  "generated_at": "2024-06-20T08:00:00Z",
  "grouping_strategy": "daily",
  "mosaic_groups": [
    {
      "mosaic_id": "mosaic_20240615",
      "date": "2024-06-15",
      "scenes": [
        {
          "tif_path": "data/processed/step_09_final/S1A_..._IW2_sigma0_dB.tif",
          "scene_id": "S1A_IW_SLC__1SDV_20240615T101234_...",
          "subswath": "IW2",
          "acquisition_datetime": "2024-06-15T10:12:34Z",
          "bounds": [-4.1, 51.2, 9.8, 61.9],
          "valid_frac": 0.73,
          "bands": ["VV_dB", "VH_dB"]
        }
      ],
      "combined_bounds": [-5.0, 51.0, 10.0, 62.0],
      "total_scenes": 3
    }
  ]
}
```

---

### Step 11 — Footprint Analysis
**File**: `mosaic/step_11_footprint_analysis.py`

**Purpose**: For each mosaic group, compute the precise valid-data footprint polygon per scene (not just the bounding box), detect pairwise spatial overlaps, and report the extent of the overlap regions. This informs the merge strategy in step 13 and flags potential seam artefacts.

**Input**:
```
data/processed/step_10_mosaic_inventory/
    mosaic_inventory.json

data/processed/step_09_final/
    {scene_tif_paths listed in inventory}   ← read pixel values to find valid extents
```

**Processing**:
- For each scene GeoTIFF in each mosaic group:
  - Read VV band as masked array (nodata → masked)
  - Extract the valid-data extent as a polygon using `rasterio.features.shapes` on the validity mask
  - Simplify the polygon (tolerance ~5 px) to reduce vertex count
  - Store as shapely geometry
- For each pair of scenes within a group:
  - Compute intersection polygon of their valid-data footprints
  - Compute overlap area as fraction of each scene's area
  - Flag "heavy overlap" if overlap fraction > 20%
- Write footprints as GeoPackage (one layer per mosaic group)
- Write overlap report as JSON

**Output**:
```
data/processed/step_11_footprint_analysis/
    footprints.gpkg                         ← vector layer: one polygon per scene
    overlap_report.json                     ← pairwise overlap statistics per group
```

**overlap_report.json schema (per group)**:
```json
{
  "mosaic_id": "mosaic_20240615",
  "pairs": [
    {
      "scene_a": "S1A_..._IW2_sigma0_dB.tif",
      "scene_b": "S1A_..._IW3_sigma0_dB.tif",
      "overlap_area_deg2": 0.045,
      "overlap_frac_a": 0.08,
      "overlap_frac_b": 0.07,
      "heavy_overlap": false
    }
  ]
}
```

---

### Step 12 — Align (Reproject + Common Grid → VRT)
**File**: `mosaic/step_12_align.py`

**Purpose**: Ensure all input scenes in a mosaic group share the same CRS, pixel spacing, and are snapped to a common pixel grid. Produces a GDAL Virtual Raster (VRT) per group — a lightweight XML file that references the originals without copying data. The VRT is the direct input to step 13.

**Input**:
```
data/processed/step_10_mosaic_inventory/
    mosaic_inventory.json

data/processed/step_09_final/
    {scene GeoTIFFs for each group}

config/mosaic_config.yaml                 ← output.crs, output.pixel_spacing
```

**Processing**:
- For each mosaic group:
  - Define the output grid: CRS = `EPSG:4326`, pixel spacing from config
  - Snap origin to grid: `origin_lon = floor(combined_bounds.west / spacing) × spacing`
  - For each scene:
    - If CRS already matches: warp is trivial (identity + snap)
    - Reproject + align to common grid using `rasterio.warp.reproject` or `gdalwarp`
    - Write aligned GeoTIFF or reuse original if already aligned (check affine transform)
  - Build a GDAL VRT that references all aligned scenes for this group
  - The VRT stacks the scenes as separate input sources for the mosaic step

**Output**:
```
data/processed/step_12_align/
    {mosaic_id}/
        {scene_id}_aligned.tif          ← aligned scene (only if reprojection needed)
        {mosaic_id}.vrt                 ← GDAL VRT referencing all aligned inputs
        align_meta.json                 ← grid origin, spacing, CRS, scene list
```

**align_meta.json schema**:
```json
{
  "mosaic_id": "mosaic_20240615",
  "output_crs": "EPSG:4326",
  "pixel_spacing": 0.0001,
  "grid_origin": [-5.0, 62.0],
  "output_shape": [110000, 150000],
  "input_scenes": [
    {
      "original": "data/processed/step_09_final/S1A_..._IW2_sigma0_dB.tif",
      "aligned":  "data/processed/step_12_align/mosaic_20240615/S1A_..._aligned.tif",
      "reprojected": false
    }
  ],
  "vrt_path": "data/processed/step_12_align/mosaic_20240615/mosaic_20240615.vrt"
}
```

---

### Step 13 — Mosaic
**File**: `mosaic/step_13_mosaic.py`

**Purpose**: Merge all aligned scenes for a mosaic group into a single continuous GeoTIFF using the configured overlap resolution strategy. Write the result as a **Cloud-Optimized GeoTIFF (COG)** with internal tiling and overviews for efficient spatial access.

**Input**:
```
data/processed/step_12_align/
    {mosaic_id}/
        {mosaic_id}.vrt                 ← references all aligned input scenes
        align_meta.json                 ← grid parameters

config/mosaic_config.yaml               ← overlap.resolution_strategy,
                                           output.compress, output.cog_blocksize,
                                           output.overviews
```

**Processing**:
- For each mosaic group:
  - Open all input scenes from the VRT (via `rasterio.merge` or manual pixel-by-pixel)
  - Apply overlap resolution per pixel:
    - `latest`: for each pixel, use value from scene with most recent `acquisition_datetime`
    - `mean`: arithmetic mean of all valid values at this pixel position
    - `median`: median of all valid values (robust to outliers, good for composites)
    - `max`: maximum value (brightest pixel — maximises chance of capturing ship returns)
  - Handle nodata: a pixel covered by at least one valid scene → not nodata in output
  - Write merged float32 array to a temporary GeoTIFF
  - Convert to COG:
    - Add internal tiling (`cog_blocksize × cog_blocksize`)
    - Build overviews at configured levels (e.g., 2, 4, 8, 16, 32)
    - Rewrite with GDAL COPY_SRC_OVERVIEWS=YES to embed overviews
  - Write final COG

**Output**:
```
data/processed/step_13_mosaic/
    {mosaic_id}_mosaic.tif              ← Cloud-Optimized GeoTIFF, 2-band, float32
    {mosaic_id}_mosaic_meta.json        ← provenance: input scenes, strategy, timestamps
```

**GeoTIFF properties**:
```
CRS:             EPSG:4326
Bands:           2  (band 1 = VV_dB, band 2 = VH_dB)
Dtype:           float32
Nodata:          -9999.0
Compression:     DEFLATE  (or as configured)
Tiling:          512 × 512 internal tiles
Overviews:       2, 4, 8, 16, 32  (embedded)
COG-compliant:   yes (validated with cogeo-mosaic or rio-cogeo)
Band names:      VV_dB, VH_dB  (stored in GeoTIFF tags)
Tags:            mosaic_id, date, overlap_strategy, pipeline_version,
                 input_scene_count, acquisition_datetimes
```

**mosaic_meta.json schema**:
```json
{
  "mosaic_id": "mosaic_20240615",
  "output_path": "data/processed/step_13_mosaic/mosaic_20240615_mosaic.tif",
  "date": "2024-06-15",
  "overlap_strategy": "latest",
  "input_scene_count": 3,
  "input_scenes": ["S1A_..._IW2", "S1A_..._IW3", "S1B_..._IW2"],
  "bounds": [-5.0, 51.0, 10.0, 62.0],
  "shape": [110000, 150000],
  "valid_pixel_fraction": 0.81,
  "cog_compliant": true,
  "created_at": "2024-06-20T09:14:00Z"
}
```

---

### Step 14 — Quality Assessment
**File**: `mosaic/step_14_qa.py`

**Purpose**: Validate the mosaic before tiling. Detect data gaps (missing coverage areas), seam artefacts at scene boundaries, statistical anomalies, and check COG compliance. Produces a human-readable QA report and a gap mask raster.

**Input**:
```
data/processed/step_13_mosaic/
    {mosaic_id}_mosaic.tif
    {mosaic_id}_mosaic_meta.json

data/processed/step_11_footprint_analysis/
    overlap_report.json                 ← seam locations to check

data/masks/
    north_sea.gpkg                      ← expected coverage area
```

**Processing**:
- For each mosaic:
  - **Gap detection**: rasterize the North Sea polygon to the mosaic grid; pixels inside North Sea but nodata in mosaic → data gap. Report gap fraction and location.
  - **Seam detection**: sample pixel values along scene boundary lines (from overlap_report); compute mean absolute difference across seams; flag seams with difference > 3 dB
  - **Statistics per band**:
    - Mean, std, min, max of valid pixels
    - Histogram (50 bins)
    - Percentiles: P1, P5, P25, P50, P75, P95, P99
  - **COG compliance**: call `rio-cogeo` validation (`cogeo validate`)
  - **Nodata fraction**: fraction of North Sea pixels that are nodata
  - Write QA report JSON + gap mask GeoTIFF

**Output**:
```
data/processed/step_14_qa/
    {mosaic_id}_qa_report.json          ← full statistics + pass/fail flags
    {mosaic_id}_gap_mask.tif            ← uint8: 1=valid, 0=gap, 2=outside_roi
    {mosaic_id}_histogram_VV.png        ← VV dB histogram plot
    {mosaic_id}_histogram_VH.png        ← VH dB histogram plot
```

**qa_report.json schema**:
```json
{
  "mosaic_id": "mosaic_20240615",
  "overall_pass": true,
  "checks": {
    "gap_fraction_north_sea": 0.04,
    "gap_fraction_pass": true,
    "max_seam_difference_db": 1.2,
    "seam_check_pass": true,
    "cog_compliant": true,
    "valid_pixel_fraction": 0.81
  },
  "band_stats": {
    "VV_dB": {
      "mean": -14.3, "std": 4.1,
      "p5": -22.1,   "p95": -6.8,
      "histogram_edges": [-30, ...],
      "histogram_counts": [120, ...]
    },
    "VH_dB": {
      "mean": -20.1, "std": 3.8,
      "p5": -27.3,   "p95": -13.2
    }
  }
}
```

---

### Step 15 — Tile (ML-Ready Chips)
**File**: `mosaic/step_15_tile.py`

**Purpose**: Chip the mosaic into fixed-size tiles for ML training. Apply the configured stride for overlap between adjacent chips. Skip chips that are mostly nodata or outside the sea mask. Write each chip as a GeoTIFF preserving CRS and affine transform. Optionally write empty YOLO-format label files alongside each chip.

**Input**:
```
data/processed/step_13_mosaic/
    {mosaic_id}_mosaic.tif              ← full mosaic, 2-band float32 COG

data/processed/step_14_qa/
    {mosaic_id}_qa_report.json          ← skip mosaics that failed QA

data/masks/
    north_sea.gpkg                      ← sea mask for chip filtering

config/mosaic_config.yaml               ← tiling.chip_size, tiling.stride,
                                           tiling.min_valid_frac, tiling.min_sea_frac,
                                           tiling.save_empty_label
```

**Processing**:
- For each mosaic that passed QA:
  - Open mosaic with rasterio; read dimensions and affine transform
  - Rasterize North Sea + land masks to the mosaic grid (or reuse step_14 gap mask)
  - Slide a `chip_size × chip_size` window across the mosaic with step `stride`:
    - Read chip from mosaic (both bands)
    - Compute `valid_frac`: fraction of pixels that are not nodata
    - Compute `sea_frac`: fraction of pixels that are valid sea pixels
    - **Skip** if `valid_frac < min_valid_frac` or `sea_frac < min_sea_frac`
    - Compute chip's geographic bounds from affine transform + (row_off, col_off)
    - Write chip as GeoTIFF with embedded CRS + affine transform
    - If `save_empty_label=true`: write empty `{chip_name}.txt` (YOLO format, no ships annotated yet)
  - Write a chips index CSV listing all chip paths, bounds, mosaic source

**Output**:
```
data/processed/step_15_tiles/
    {mosaic_id}/
        images/
            {mosaic_id}_r{row:06d}_c{col:06d}.tif      ← 2-band chip, float32
            {mosaic_id}_r{row:06d}_c{col:06d}.tif
            ...
        labels/
            {mosaic_id}_r{row:06d}_c{col:06d}.txt      ← empty YOLO label (no ships yet)
            ...
        chips_index.csv                                 ← metadata for every chip
        tiling_meta.json                                ← parameters used
```

**GeoTIFF chip properties**:
```
CRS:        EPSG:4326
Bands:      2  (VV_dB, VH_dB)
Dtype:      float32
Shape:      640 × 640 px  (configurable)
Nodata:     -9999.0
Tags:       mosaic_id, row_offset, col_offset, bounds, acquisition_date
```

**chips_index.csv columns**:
```
chip_id, tif_path, label_path, mosaic_id, acquisition_date,
west, south, east, north, valid_frac, sea_frac, row_offset, col_offset
```

**tiling_meta.json schema**:
```json
{
  "mosaic_id": "mosaic_20240615",
  "chip_size": 640,
  "stride": 512,
  "min_valid_frac": 0.5,
  "min_sea_frac": 0.3,
  "total_chips_generated": 4821,
  "total_chips_skipped": 1204,
  "skip_reasons": {
    "low_valid": 891,
    "low_sea": 313
  }
}
```

---

## Orchestrator

**File**: `mosaic/run_mosaic.py`

```python
# Usage:
#   python run_mosaic.py                                 # process all mosaic groups
#   python run_mosaic.py --mosaic mosaic_20240615        # single group
#   python run_mosaic.py --from-step 13                  # resume from step 13
#   python run_mosaic.py --steps 14,15                   # run specific steps only
#   python run_mosaic.py --overlap-strategy max          # override config at runtime

STEPS = [
    ("10", "step_10_mosaic_inventory",   "Scan + group step_09 outputs"),
    ("11", "step_11_footprint_analysis", "Compute footprints + overlaps"),
    ("12", "step_12_align",              "Reproject + snap to grid → VRT"),
    ("13", "step_13_mosaic",             "Merge scenes → COG"),
    ("14", "step_14_qa",                 "Quality assessment"),
    ("15", "step_15_tile",               "Chip mosaic → ML tiles"),
]
```

---

## Data Flow Summary

```
data/processed/step_09_final/
    {scene_id}_IW{n}_sigma0_dB.tif   (N scenes, each covering a sub-swath)
         │
         ▼
step_10  →  mosaic_inventory.json          (scenes grouped by date/orbit)
            scene_footprints.geojson
         │
         ▼
step_11  →  footprints.gpkg               (precise valid-data polygons)
            overlap_report.json            (pairwise overlap stats)
         │
         ▼
step_12  →  {mosaic_id}.vrt               (aligned inputs, common grid)
            {scene}_aligned.tif            (only if reprojection needed)
         │
         ▼
step_13  →  {mosaic_id}_mosaic.tif        (COG, 2-band, full North Sea coverage)
            {mosaic_id}_mosaic_meta.json
         │
         ▼
step_14  →  {mosaic_id}_qa_report.json    (pass/fail + statistics)
            {mosaic_id}_gap_mask.tif
         │
         ▼ (skip mosaics that failed QA)
step_15  →  {mosaic_id}/images/*.tif      (640×640 chips, 2-band)
            {mosaic_id}/labels/*.txt       (empty YOLO labels)
            chips_index.csv
```

---

## Key Design Decisions

1. **VRT in step 12, merge in step 13** — the VRT is cheap (just XML pointers), so step 12 is fast and reversible. The expensive pixel merge happens only in step 13, making it easy to re-run step 13 with a different overlap strategy without redoing alignment.

2. **COG output in step 13** — internal tiling (512×512) and embedded overviews allow efficient spatial reads in step 15. Reading a 640×640 chip from a COG takes milliseconds; reading from an unoptimised GeoTIFF requires scanning the full file.

3. **Gap mask saved in step 14** — this is reused in step 15 to efficiently compute `sea_frac` without re-rasterising the vector masks per chip.

4. **Empty label files in step 15** — writing a `.txt` alongside every chip from the start makes the output directory ready to import directly into Label Studio or YOLO. AIS-based auto-labelling (from `ml_ship_detection_strategy.md`) populates these files in a later step.

5. **Overlap strategies for ship detection**:
   - Use `latest` for general analysis (most up-to-date scene wins)
   - Use `max` when you want to maximise the chance of capturing ship returns (ships move between passes — taking the brightest pixel increases recall)
   - Use `median` for clean ocean background estimation (useful as a reference map)

6. **`chips_index.csv` is the bridge to ML** — it provides the full spatial context (bounds, acquisition date, source mosaic) for every chip. The AIS labelling pipeline reads this file to match chips to vessel positions.

---

## Python Dependencies (additions to requirements.txt)

```
rio-cogeo        # COG validation and creation
rasterio         # mosaic merge, windowed reads, VRT
geopandas        # footprint polygons, vector masks
shapely          # polygon intersection, footprint simplification
numpy
pandas           # chips_index.csv
matplotlib       # QA histograms
tqdm             # progress bars
```

Install COG tools:
```bash
pip install rio-cogeo
```
