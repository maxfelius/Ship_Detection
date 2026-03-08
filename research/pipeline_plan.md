# SLC Processing Pipeline — Implementation Plan

## Overview

This document specifies the folder structure, file layout, and exact inputs/outputs for each step of the 9-step processing pipeline defined in `slc_noise_valid_region.md § 7`. Each step is a standalone Python script. A shared config file controls all parameters. An orchestrator script runs the full chain.

---

## Project Folder Structure

```
ship_detection/
│
├── config/
│   └── pipeline_config.yaml          ← all parameters (ROI, polarization, paths, etc.)
│
├── pipeline/
│   ├── __init__.py
│   ├── run_pipeline.py               ← orchestrator: runs steps 00–09 in sequence
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── io.py                     ← shared load/save helpers (npz, tif, json)
│   │   ├── logging_config.py         ← structured logging setup
│   │   └── metadata.py               ← scene ID parsing, manifest helpers
│   │
│   ├── step_00_inventory.py          ← scan downloads, build scene manifest
│   ├── step_01_burst_selection.py    ← identify sub-swaths + bursts covering ROI
│   ├── step_02_orbit.py              ← download + validate precise orbit files
│   ├── step_03_calibration.py        ← apply calibration LUT → sigma0
│   ├── step_04_deburst.py            ← stitch bursts, remove black fill
│   ├── step_05_thermal_noise.py      ← subtract thermal noise LUT
│   ├── step_06_valid_mask.py         ← apply firstValidSample/lastValidSample mask
│   ├── step_07_land_sea_mask.py      ← apply North Sea + OSM land polygon mask
│   ├── step_08_terrain_correction.py ← Range-Doppler geocoding → GeoTIFF
│   └── step_09_to_db.py              ← convert sigma0 → dB, final output
│
├── data/
│   ├── downloads/                    ← raw .SAFE folders (input, read-only)
│   │   ├── S1A_IW_SLC__1SDV_20240615T101234_*.SAFE/
│   │   ├── S1A_IW_SLC__1SDV_20240620T101234_*.SAFE/
│   │   └── ...
│   │
│   ├── orbits/                       ← downloaded precise orbit .EOF files
│   │   ├── S1A_OPER_AUX_POEORB_*.EOF
│   │   └── ...
│   │
│   ├── dem/                          ← DEM tile(s) for terrain correction
│   │   └── copernicus_dem_30m_north_sea.tif
│   │
│   ├── masks/                        ← static vector masks (downloaded once)
│   │   ├── north_sea.gpkg            ← Marine Regions MRGID 2350
│   │   └── north_sea_land.gpkg       ← OSM land polygons clipped to North Sea
│   │
│   └── processed/                    ← all intermediate + final outputs
│       ├── step_00_inventory/
│       ├── step_01_burst_selection/
│       ├── step_02_orbit/
│       ├── step_03_calibration/
│       ├── step_04_deburst/
│       ├── step_05_thermal_noise/
│       ├── step_06_valid_mask/
│       ├── step_07_land_sea_mask/
│       ├── step_08_terrain_correction/
│       └── step_09_final/
│
├── tests/
│   ├── test_step_03_calibration.py
│   └── ...
│
├── requirements.txt
└── README.md
```

---

## Config File

`config/pipeline_config.yaml` — single source of truth for all parameters:

```yaml
paths:
  downloads_dir:   "data/downloads"
  orbits_dir:      "data/orbits"
  dem_path:        "data/dem/copernicus_dem_30m_north_sea.tif"
  masks_dir:       "data/masks"
  processed_dir:   "data/processed"

roi:
  min_lon: -5.0
  max_lon: 10.0
  min_lat: 51.0
  max_lat: 62.0

sar:
  subswaths:      ["IW1", "IW2", "IW3"]   # process all; filter per scene in step_01
  polarizations:  ["VV", "VH"]
  calibration_output: "sigma0"             # "sigma0" | "beta0" | "gamma0"
  thermal_noise_algorithm: "ESA"           # "ESA" | "NERSC"

terrain_correction:
  output_crs:     "EPSG:4326"
  output_spacing: 10                       # meters

db_conversion:
  clip_min_db: -30.0
  clip_max_db:   0.0
  nodata:      -9999.0
```

---

## Step-by-Step Specification

---

### Step 00 — Inventory
**File**: `pipeline/step_00_inventory.py`

**Purpose**: Scan the downloads folder, parse scene metadata from filenames, check file integrity, and produce a manifest JSON listing every processable scene.

**Input**:
```
data/downloads/
    S1A_IW_SLC__1SDV_20240615T101234_*.SAFE/   (one or many)
config/pipeline_config.yaml
```

**Processing**:
- Glob all `.SAFE` directories (and `.zip` files) in `downloads_dir`
- Parse scene ID components from filename: mission (`S1A`/`S1B`), mode (`IW`), product type (`SLC`), polarization (`1SDV`), acquisition datetime, orbit number, tile ID
- Verify the `.SAFE` folder has required sub-folders: `annotation/`, `measurement/`, `support/`, `manifest.safe`
- Extract scene footprint (bounding box) from `manifest.safe`
- Filter to scenes that intersect the configured ROI
- Write one manifest entry per scene

**Output**:
```
data/processed/step_00_inventory/
    manifest.json                    ← list of all valid scenes with metadata
```

**manifest.json schema (per entry)**:
```json
{
  "scene_id": "S1A_IW_SLC__1SDV_20240615T101234_20240615T101301_054321_069ABC",
  "safe_path": "data/downloads/S1A_IW_SLC__1SDV_20240615T101234_*.SAFE",
  "mission": "S1A",
  "acquisition_datetime": "2024-06-15T10:12:34Z",
  "orbit_number": 54321,
  "footprint_bbox": [-6.1, 50.2, 11.3, 63.1],
  "intersects_roi": true,
  "status": "ready"
}
```

---

### Step 01 — Burst Selection (TOPSAR-Split)
**File**: `pipeline/step_01_burst_selection.py`

**Purpose**: For each scene in the manifest, identify which sub-swaths and burst indices geographically cover the configured ROI. Record only what is needed — avoids loading irrelevant data in all downstream steps.

**Input**:
```
data/processed/step_00_inventory/manifest.json
data/downloads/{scene_id}.SAFE/                  ← read annotation XML only
config/pipeline_config.yaml                       ← roi, subswaths, polarizations
```

**Processing**:
- For each scene in manifest where `intersects_roi = true`
- For each configured sub-swath (IW1/IW2/IW3) × polarization (VV/VH):
  - Open the burst GCP groups via `xarray-sentinel`
  - Compute each burst's bounding box from its GCPs
  - Check intersection with ROI polygon
  - Record matching burst indices (0–8)
- Skip sub-swaths with zero intersecting bursts
- Write one selection JSON per scene

**Output**:
```
data/processed/step_01_burst_selection/
    {scene_id}_burst_selection.json              ← one file per scene
```

**burst_selection.json schema**:
```json
{
  "scene_id": "S1A_IW_SLC__...",
  "safe_path": "data/downloads/...",
  "acquisition_datetime": "2024-06-15T10:12:34Z",
  "selections": [
    {
      "subswath": "IW2",
      "polarization": "VV",
      "burst_indices": [2, 3, 4, 5],
      "burst_count": 4
    },
    {
      "subswath": "IW2",
      "polarization": "VH",
      "burst_indices": [2, 3, 4, 5],
      "burst_count": 4
    }
  ]
}
```

---

### Step 02 — Orbit File
**File**: `pipeline/step_02_orbit.py`

**Purpose**: Download the precise orbit file (POD — Precise Orbit Determination) for each scene and validate it covers the acquisition time. Precise orbits improve geocoding accuracy to ~5 cm vs. ~10 cm for restituted orbits.

**Input**:
```
data/processed/step_01_burst_selection/{scene_id}_burst_selection.json
config/pipeline_config.yaml                       ← orbits_dir
```

**Processing**:
- Extract acquisition datetime and mission from burst selection JSON
- Check `orbits_dir` for an existing `.EOF` file covering the acquisition time
- If not found, download from ESA's orbit server:
  - URL: `https://step.esa.int/auxdata/orbits/Sentinel-1/POEORB/{mission}/{year}/{month}/`
  - Or via `sentineleof` Python package (`pip install sentineleof`)
- Validate orbit file time coverage spans acquisition start → end
- Write orbit status per scene

**Output**:
```
data/orbits/
    S1A_OPER_AUX_POEORB_OPOD_20240617T121234_V20240614T225942_20240616T005942.EOF

data/processed/step_02_orbit/
    {scene_id}_orbit_status.json
```

**orbit_status.json schema**:
```json
{
  "scene_id": "S1A_IW_SLC__...",
  "orbit_file": "data/orbits/S1A_OPER_AUX_POEORB_*.EOF",
  "orbit_type": "POEORB",
  "covers_acquisition": true,
  "status": "ok"
}
```

---

### Step 03 — Calibration
**File**: `pipeline/step_03_calibration.py`

**Purpose**: Convert raw complex DN (digital number) pixel values to physical backscatter intensity (sigma0). Applies the radiometric calibration LUT from the annotation XML. Outputs amplitude arrays in slant-range geometry, per burst, per sub-swath × polarization.

**Input**:
```
data/downloads/{scene_id}.SAFE/
    measurement/s1a-iw{n}-slc-{pol}-*.tiff        ← raw complex pixels
    annotation/calibration/calibration-s1a-iw{n}-slc-{pol}-*.xml  ← calibration LUT

data/processed/step_01_burst_selection/{scene_id}_burst_selection.json
```

**Processing**:
- For each (sub-swath, polarization, burst_index) in burst_selection:
  - Load the complex burst array via `xarray-sentinel`
  - Load calibration LUT (sigmaNought) from calibration XML
  - Interpolate LUT to every pixel: `sigma0 = |DN|² / LUT²`
  - Result is a float32 intensity array in slant-range geometry
  - Save per burst as compressed numpy array with metadata sidecar

**Output**:
```
data/processed/step_03_calibration/
    {scene_id}/
        {scene_id}_IW2_VV_burst02_sigma0.npz      ← one .npz per burst
        {scene_id}_IW2_VV_burst03_sigma0.npz
        {scene_id}_IW2_VV_burst04_sigma0.npz
        {scene_id}_IW2_VV_burst05_sigma0.npz
        {scene_id}_IW2_VH_burst02_sigma0.npz
        ...
        {scene_id}_calibration_meta.json           ← parameters used
```

**NPZ contents** (per burst):
```
sigma0      : float32 array (n_lines × n_samples)   ← calibrated intensity
azimuth_time: float64 array (n_lines,)               ← UTC seconds since epoch
range_time  : float64 array (n_samples,)             ← two-way slant range (s)
```

---

### Step 04 — Deburst
**File**: `pipeline/step_04_deburst.py`

**Purpose**: Stitch the individual burst arrays (from step 03) into a single continuous sub-swath image per (sub-swath × polarization). Removes the black-fill zero gaps between bursts. Produces one array spanning all selected bursts.

**Input**:
```
data/processed/step_03_calibration/{scene_id}/
    {scene_id}_IW2_VV_burst0{N}_sigma0.npz        ← all bursts for this sub-swath/pol

data/processed/step_01_burst_selection/{scene_id}_burst_selection.json
```

**Processing**:
- For each (sub-swath, polarization):
  - Load all burst NPZ files in azimuth-time order
  - Identify burst overlap regions (burst N's last lines overlap with burst N+1's first lines)
  - In the overlap: average or use higher-quality half (burst centre > burst edge)
  - Concatenate bursts along the azimuth dimension, discarding overlap duplicates
  - Concatenate azimuth_time and range_time coordinate arrays accordingly
  - Result: one continuous sigma0 array spanning all selected bursts

**Output**:
```
data/processed/step_04_deburst/
    {scene_id}/
        {scene_id}_IW2_VV_debursted.npz
        {scene_id}_IW2_VH_debursted.npz
        {scene_id}_deburst_meta.json
```

**NPZ contents**:
```
sigma0      : float32 array (total_lines × n_samples)
azimuth_time: float64 array (total_lines,)
range_time  : float64 array (n_samples,)
burst_starts: int array     ← line index where each burst starts (for reference)
```

---

### Step 05 — Thermal Noise Removal
**File**: `pipeline/step_05_thermal_noise.py`

**Purpose**: Subtract the thermal noise floor from sigma0 intensity. Uses the noise LUT stored in the annotation XML (ESA algorithm) or the improved NERSC algorithm via `sentinel1denoised`. Critical for VH; significantly improves VV near sub-swath edges.

**Input**:
```
data/processed/step_04_deburst/{scene_id}/
    {scene_id}_IW2_VV_debursted.npz
    {scene_id}_IW2_VH_debursted.npz

data/downloads/{scene_id}.SAFE/
    annotation/calibration/noise-s1a-iw{n}-slc-{pol}-*.xml   ← noise LUT

config/pipeline_config.yaml                       ← thermal_noise_algorithm
```

**Processing**:
- Load debursted sigma0 array and its azimuth/range time coordinates
- Load the noise range vectors from the noise XML annotation
- Interpolate noise LUT to every pixel using `RectBivariateSpline`
- Subtract: `sigma0_denoised = max(sigma0 - noise_lut, 0)`  (clip at zero)
- Record per-pixel SNR: `snr = sigma0 / noise_lut`

**Output**:
```
data/processed/step_05_thermal_noise/
    {scene_id}/
        {scene_id}_IW2_VV_denoised.npz
        {scene_id}_IW2_VH_denoised.npz
        {scene_id}_thermal_noise_meta.json
```

**NPZ contents**:
```
sigma0      : float32 array   ← noise-subtracted intensity
snr         : float32 array   ← signal-to-noise ratio per pixel
azimuth_time: float64 array
range_time  : float64 array
```

---

### Step 06 — Valid Pixel Mask
**File**: `pipeline/step_06_valid_mask.py`

**Purpose**: Build the per-pixel valid data mask from `firstValidSample` / `lastValidSample` values in the annotation XML (the exact sawtooth-shaped valid boundary). Set invalid pixels to `NaN`. Also erodes the border by a configurable number of pixels for safety.

**Input**:
```
data/processed/step_05_thermal_noise/{scene_id}/
    {scene_id}_IW2_VV_denoised.npz
    {scene_id}_IW2_VH_denoised.npz

data/downloads/{scene_id}.SAFE/
    annotation/s1a-iw{n}-slc-{pol}-*.xml          ← firstValidSample/lastValidSample

data/processed/step_01_burst_selection/{scene_id}_burst_selection.json
```

**Processing**:
- Parse `firstValidLine`, `lastValidLine`, `firstValidSample`, `lastValidSample` for each burst from the annotation XML
- Build a boolean valid mask array matching the debursted array dimensions
- Account for deburst stitching: adjust line offsets to align with the stacked array
- Optionally erode mask edges by N pixels (`border_erosion_pixels` from config)
- Apply: `sigma0[~valid_mask] = NaN`
- Save mask separately (uint8) for inspection

**Output**:
```
data/processed/step_06_valid_mask/
    {scene_id}/
        {scene_id}_IW2_VV_valid.npz        ← sigma0 with NaN outside valid region
        {scene_id}_IW2_VH_valid.npz
        {scene_id}_IW2_valid_mask.npy      ← bool mask (shared VV/VH, same geometry)
        {scene_id}_valid_mask_meta.json
```

**NPZ contents**:
```
sigma0      : float32 array   ← NaN outside valid region
azimuth_time: float64 array
range_time  : float64 array
```

---

### Step 07 — Land/Sea Mask
**File**: `pipeline/step_07_land_sea_mask.py`

**Purpose**: Build a lat/lon coordinate grid for each pixel (using GCP interpolation), then classify pixels as sea (inside North Sea polygon, outside land polygons) or land/out-of-area. Set non-sea pixels to `NaN`.

**Input**:
```
data/processed/step_06_valid_mask/{scene_id}/
    {scene_id}_IW2_VV_valid.npz
    {scene_id}_IW2_VH_valid.npz
    {scene_id}_IW2_valid_mask.npy

data/downloads/{scene_id}.SAFE/
    annotation/s1a-iw{n}-slc-{pol}-*.xml          ← geolocationGrid GCPs

data/masks/
    north_sea.gpkg                                 ← Marine Regions polygon
    north_sea_land.gpkg                            ← OSM land polygons
```

**Processing**:
- Load GCP grid (lat/lon at sparse pixel positions) from annotation XML
- Fit `RectBivariateSpline` interpolators for lat and lon over the full pixel grid
- Evaluate interpolators → `lat_grid`, `lon_grid` arrays (same shape as sigma0)
- Rasterize North Sea polygon and land polygon to the same grid
- `sea_mask = in_north_sea & ~on_land & valid_mask`
- Set `sigma0[~sea_mask] = NaN`
- Save coordinate grids and sea mask

**Output**:
```
data/processed/step_07_land_sea_mask/
    {scene_id}/
        {scene_id}_IW2_VV_sea.npz             ← sigma0, NaN on land + outside ROI
        {scene_id}_IW2_VH_sea.npz
        {scene_id}_IW2_lat_grid.npy           ← lat per pixel (shared geometry)
        {scene_id}_IW2_lon_grid.npy           ← lon per pixel
        {scene_id}_IW2_sea_mask.npy           ← bool: True = valid sea pixel
        {scene_id}_land_sea_meta.json
```

**NPZ contents**:
```
sigma0      : float32 array   ← NaN on land, borders, and outside North Sea
azimuth_time: float64 array
range_time  : float64 array
```

---

### Step 08 — Terrain Correction (Geocoding)
**File**: `pipeline/step_08_terrain_correction.py`

**Purpose**: Reproject from slant-range geometry to a geographic coordinate system (WGS84). Uses the Range-Doppler geocoding equations with precise orbit state vectors and a DEM. Output is a standard GeoTIFF readable by any GIS tool.

**Input**:
```
data/processed/step_07_land_sea_mask/{scene_id}/
    {scene_id}_IW2_VV_sea.npz
    {scene_id}_IW2_VH_sea.npz
    {scene_id}_IW2_lat_grid.npy
    {scene_id}_IW2_lon_grid.npy
    {scene_id}_IW2_sea_mask.npy

data/orbits/{scene_id_orbit}.EOF                   ← precise orbit state vectors
data/dem/copernicus_dem_30m_north_sea.tif          ← DEM for terrain correction
config/pipeline_config.yaml                        ← output_crs, output_spacing
```

**Processing**:
- Load sigma0 array + lat_grid + lon_grid from step 07
- Define output GeoTIFF grid: regular lat/lon grid at configured spacing (e.g. 10 m → ~0.0001°)
- For each output pixel: interpolate sigma0 from the input slant-range grid using the lat/lon arrays (nearest neighbour or bilinear)
- Apply DEM-based correction for pixel position accuracy at coastlines
- Write multi-band GeoTIFF: band 1 = VV sigma0, band 2 = VH sigma0
- Set nodata = NaN, embed CRS and affine transform

**Output**:
```
data/processed/step_08_terrain_correction/
    {scene_id}/
        {scene_id}_IW2_sigma0_geocoded.tif     ← 2-band GeoTIFF (VV, VH), float32
        {scene_id}_terrain_correction_meta.json
```

**GeoTIFF properties**:
```
CRS:        EPSG:4326
Bands:      2 (band 1 = VV sigma0, band 2 = VH sigma0)
Dtype:      float32
Nodata:     NaN
Compression: LZW
Tags:       scene_id, acquisition_datetime, processing_version
```

---

### Step 09 — Convert to dB (Final Output)
**File**: `pipeline/step_09_to_db.py`

**Purpose**: Convert linear sigma0 intensity to decibels (`10 × log10(sigma0)`), clip to a sensible range, and write the final analysis-ready GeoTIFF. This is the file consumed by the ML training pipeline.

**Input**:
```
data/processed/step_08_terrain_correction/{scene_id}/
    {scene_id}_IW2_sigma0_geocoded.tif

config/pipeline_config.yaml                        ← clip_min_db, clip_max_db, nodata
```

**Processing**:
- Read the geocoded float32 sigma0 GeoTIFF (bands: VV, VH)
- Convert: `sigma0_dB = 10 × log10(sigma0)`  (NaN-safe: where sigma0 ≤ 0 → NaN)
- Clip to `[clip_min_db, clip_max_db]` (default: `[-30, 0]` dB)
- Scale to uint16 if desired for storage efficiency: `uint16 = (dB - min) / (max - min) × 65535`
- Alternatively keep as float32 dB
- Write final output GeoTIFF with full metadata tags

**Output**:
```
data/processed/step_09_final/
    {scene_id}_IW2_sigma0_dB.tif               ← analysis-ready, 2-band GeoTIFF
    processing_log_{scene_id}.json             ← full provenance: all step params + timestamps
```

**GeoTIFF properties**:
```
CRS:        EPSG:4326
Bands:      2 (band 1 = VV dB, band 2 = VH dB)
Dtype:      float32  (or uint16 with scale/offset metadata)
Nodata:     -9999.0
Range:      [-30, 0] dB
Compression: LZW
Tags:       scene_id, acquisition_datetime, orbit_file, dem_version,
            processing_steps, pipeline_version
```

---

## Orchestrator

**File**: `pipeline/run_pipeline.py`

Runs all steps for all scenes, with error handling and resume support:

```python
# Usage:
#   python run_pipeline.py                        # process all scenes
#   python run_pipeline.py --scene S1A_IW_SLC_..  # single scene
#   python run_pipeline.py --from-step 5          # resume from step 05
#   python run_pipeline.py --steps 3,4,5          # run specific steps only

STEPS = [
    ("00", "step_00_inventory",          "Scan downloads"),
    ("01", "step_01_burst_selection",    "Select bursts"),
    ("02", "step_02_orbit",              "Download orbits"),
    ("03", "step_03_calibration",        "Calibrate → sigma0"),
    ("04", "step_04_deburst",            "Deburst"),
    ("05", "step_05_thermal_noise",      "Thermal noise removal"),
    ("06", "step_06_valid_mask",         "Valid pixel mask"),
    ("07", "step_07_land_sea_mask",      "Land/sea mask"),
    ("08", "step_08_terrain_correction", "Terrain correction → GeoTIFF"),
    ("09", "step_09_to_db",              "Convert to dB → final output"),
]
```

---

## Data Flow Summary

```
data/downloads/{scene}.SAFE
         │
         ▼
step_00  → manifest.json
         │
         ▼
step_01  → {scene}_burst_selection.json
         │
         ▼
step_02  → {scene}_orbit_status.json  +  data/orbits/*.EOF
         │
         ▼
step_03  → {scene}_IW{n}_{pol}_burst{NN}_sigma0.npz  (one per burst)
         │
         ▼
step_04  → {scene}_IW{n}_{pol}_debursted.npz         (one per swath/pol)
         │
         ▼
step_05  → {scene}_IW{n}_{pol}_denoised.npz
         │
         ▼
step_06  → {scene}_IW{n}_{pol}_valid.npz  +  {scene}_IW{n}_valid_mask.npy
         │
         ▼
step_07  → {scene}_IW{n}_{pol}_sea.npz  +  lat/lon grids  +  sea_mask.npy
         │
         ▼
step_08  → {scene}_IW{n}_sigma0_geocoded.tif          (GeoTIFF, 2-band)
         │
         ▼
step_09  → {scene}_IW{n}_sigma0_dB.tif                (final, analysis-ready)
```

---

## Intermediate Format Conventions

| Format | When used | Why |
|---|---|---|
| `.json` | Metadata, manifests, selection results | Human-readable, small, inspectable |
| `.npz` (compressed numpy) | Slant-range arrays (steps 03–07) | Fast I/O, preserves float32 precision, no CRS needed yet |
| `.npy` | Masks, coordinate grids (boolean/float) | Simpler than npz for single arrays |
| `.tif` (GeoTIFF) | From step 08 onwards | Geographic coordinates embedded, GIS-compatible |
| `.EOF` | Orbit files | ESA standard, parsed by `sentineleof` |
| `.gpkg` (GeoPackage) | Static vector masks | Open standard, single file, geopandas-native |

---

## Python Dependencies (requirements.txt)

```
xarray-sentinel        # read SLC bursts + GCPs
sarsen                 # terrain correction (Range-Doppler)
rasterio               # read/write GeoTIFF
numpy
scipy                  # RectBivariateSpline for coordinate interpolation
geopandas              # vector mask operations
shapely
sentineleof            # download precise orbit files
requests               # Marine Regions WFS download
pyyaml                 # config file parsing
tqdm                   # progress bars
loguru                 # structured logging
```

---

## Notes

1. **Steps 03–07 work in slant-range geometry** (radar pixel grid, not geographic). Coordinates are azimuth_time × range_time. Geographic coordinates are only introduced in step 08.

2. **Step 01 drives all downstream steps**: every subsequent step iterates over the `selections` list in the burst_selection JSON. If you want to process only IW2 or only VV, change the config — step 01 propagates this.

3. **Steps are idempotent**: each step checks if its output already exists and skips reprocessing unless `--force` is passed to `run_pipeline.py`. Safe to re-run after a crash.

4. **Per-scene subdirectories** in steps 03–08 keep outputs organised when processing many scenes simultaneously.

5. **The lat/lon grids** computed in step 07 (from GCP interpolation) are approximate (~10–50 m accuracy over flat ocean). For the final terrain-corrected GeoTIFF in step 08, the Range-Doppler model gives the precise output pixel positions.
