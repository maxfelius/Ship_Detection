# Ship Detection — Sentinel-1 SAR Pipeline

End-to-end pipeline for detecting ships in the North Sea using Sentinel-1 IW SLC radar imagery. Raw bursts are downloaded from the Copernicus Data Space, calibrated, denoised, geocoded, and converted to analysis-ready GeoTIFFs.

---

## Project Structure

```
ship_detection/
│
├── config/
│   ├── pipeline_config.yaml          ← All pipeline parameters (ROI, paths, SAR settings)
│   └── mosaic_config.yaml            ← Mosaic grouping, overlap, tiling, and COG parameters
│
├── configs/
│   └── north_sea_bbox.yaml           ← Region bounding box definition
│
├── pipeline/                         ← Processing pipeline (steps 00–15)
│   ├── run_pipeline.py               ← Orchestrator: runs steps 00–15
│   ├── utils/
│   │   ├── io.py                     ← Load/save helpers (json, npz, npy, GeoTIFF)
│   │   ├── logging_config.py         ← Logging setup
│   │   └── metadata.py               ← SAFE filename parsing, XML path helpers
│   ├── step_00_inventory.py          ← Scan raw data, build manifest
│   ├── step_01_burst_selection.py    ← Filter bursts by ROI
│   ├── step_02_orbit.py              ← Check/download orbit files
│   ├── step_03_calibration.py        ← DN → sigma0
│   ├── step_04_deburst.py            ← Stitch bursts
│   ├── step_05_thermal_noise.py      ← Subtract noise LUT
│   ├── step_06_valid_mask.py         ← Mask invalid border pixels
│   ├── step_07_land_sea_mask.py      ← Apply land/sea mask
│   ├── step_08_terrain_correction.py ← Reproject to WGS84 GeoTIFF
│   ├── step_09_to_db.py              ← Convert to dB, final output
│   ├── step_10_mosaic_inventory.py   ← Group scenes by date → mosaic_inventory.json
│   ├── step_11_footprint_analysis.py ← Valid-data footprints + pairwise overlaps
│   ├── step_12_align.py              ← Reproject to common grid → aligned TIFs + VRT
│   ├── step_13_mosaic.py             ← Merge scenes → COG mosaic
│   ├── step_14_qa.py                 ← QA statistics + gap mask
│   └── step_15_tile.py               ← 640×640 chips → ML-ready tiles
│
├── src/                              ← Reusable modules
│   ├── downloader/
│   │   ├── download_data.py          ← Download bursts from Copernicus Data Space
│   │   ├── download_metadata.py      ← Search available bursts
│   │   └── tool_requests.py          ← HTTP request utilities
│   └── preprocessing/
│       ├── amplitude.py              ← Extract amplitude from complex SLC (standalone)
│       ├── geocoding.py              ← GCP-based geocoding (standalone)
│       ├── clip_image.py             ← Clip rasters to a bounding box
│       └── mosaic.py                 ← Mosaic multiple burst TIFFs
│
├── data/
│   ├── raw/sentinel1/                ← Downloaded .SAFE burst directories (input)
│   ├── cache/                        ← Download cache (zip files + index.json)
│   ├── amplitude/                    ← Output of amplitude.py (pre-pipeline)
│   ├── orbits/                       ← Precise orbit files (.EOF)
│   ├── dem/                          ← DEM for terrain correction
│   ├── masks/                        ← Vector masks (north_sea.gpkg, land.gpkg)
│   └── processed/                    ← All intermediate and final pipeline outputs
│       ├── step_00_inventory/
│       ├── step_01_burst_selection/
│       ├── step_02_orbit/
│       ├── step_03_calibration/
│       ├── step_04_deburst/
│       ├── step_05_thermal_noise/
│       ├── step_06_valid_mask/
│       ├── step_07_land_sea_mask/
│       ├── step_08_terrain_correction/
│       ├── step_09_final/            ← Analysis-ready GeoTIFFs (SAR pipeline output)
│       ├── step_10_mosaic_inventory/ ← mosaic_inventory.json, scene_footprints.geojson
│       ├── step_11_footprint_analysis/ ← footprints.gpkg, overlap_report.json
│       ├── step_12_align/            ← aligned TIFs + VRT per mosaic group
│       ├── step_13_mosaic/           ← COG mosaic TIFs
│       ├── step_14_qa/               ← qa_report.json, gap_mask.tif, histogram.png
│       └── step_15_tiles/            ← 640×640 chip TIFs + labels
│
├── notebooks/                        ← Jupyter notebooks for exploration
├── research/                         ← Algorithm design notes and references
└── tests/                            ← Unit tests
```

---

## Setup

```bash
pip install -e '.[dev]'
```

Dependencies: `numpy`, `scipy`, `rasterio`, `geopandas`, `pyyaml`, `requests`, `pytest`, `ruff`, `jupyter`

### Development environment (devcontainer)

The recommended way to develop is using the provided devcontainer, which includes Python 3.13, Jupyter, and all dev tooling pre-installed.

**Prerequisites:** [Docker](https://www.docker.com/products/docker-desktop) + [VSCode Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)

Open the repo in VSCode → click **"Reopen in Container"**. `pip install -e '.[dev]'` runs automatically.

---

## Notebooks

Exploratory notebooks live in `notebooks/`. Start JupyterLab from the project root:

```bash
jupyter lab
```

Or classic Notebook UI:

```bash
jupyter notebook
```

Then open any of the available notebooks:

| Notebook | Purpose |
|----------|---------|
| `search_north_sea_bursts.ipynb` | Search and list available bursts over the North Sea |
| `download_burst.ipynb` | Download a single burst by ID |
| `download_files.ipynb` | Batch download workflow |
| `view_image.ipynb` | Visualise a processed GeoTIFF |

> **VSCode users:** open any `.ipynb` file directly — the Jupyter extension uses the same `ipykernel` installed by `pip install -e '.[dev]'`. No separate server needed.

---

## Downloading Data

Bursts are downloaded from the [Copernicus Data Space](https://dataspace.copernicus.eu/) using your CDSE credentials.

```python
from src.downloader.download_data import data

downloader = data(username="your@email.com", password="yourpassword")
downloader.process_burst(burst_id="some-burst-uuid")
```

Downloaded `.SAFE` directories land in `data/raw/sentinel1/`. The download cache (`data/cache/index.json`) tracks which bursts have already been fetched.

To search for available bursts over the North Sea, open `notebooks/search_north_sea_bursts.ipynb`.

---

## Running the Pipeline

All parameters are in `config/pipeline_config.yaml`. Run from the project root:

```bash
# Process all scenes in data/raw/sentinel1/
python pipeline/run_pipeline.py

# Process a single scene (partial match on scene ID)
python pipeline/run_pipeline.py --scene S1C_SLC_20260307T060504

# Resume from a specific step (skips earlier steps)
python pipeline/run_pipeline.py --from-step 5

# Run only specific steps
python pipeline/run_pipeline.py --steps 3,4,5

# Force rerun even if outputs already exist
python pipeline/run_pipeline.py --force

# Verbose debug output
python pipeline/run_pipeline.py --log-level DEBUG

# Use a custom config file
python pipeline/run_pipeline.py --config config/my_config.yaml
```

---

## Pipeline Steps

Each step is idempotent — it skips processing if output already exists (unless `--force` is passed). Steps work in slant-range geometry (steps 03–07), then convert to geographic in step 08.

### SAR Processing (Steps 00–09)

| Step | File | What it does |
|------|------|--------------|
| **00** | `step_00_inventory.py` | Scans `.SAFE` dirs, parses filenames, checks ROI intersection → `manifest.json` |
| **01** | `step_01_burst_selection.py` | Parses GCPs from annotation XML, verifies burst footprints cover the ROI |
| **02** | `step_02_orbit.py` | Checks for precise orbit `.EOF` files; records "restituted" status if absent |
| **03** | `step_03_calibration.py` | Reads complex TIFF, applies calibration LUT: `sigma0 = |DN|² / LUT²` |
| **04** | `step_04_deburst.py` | Stitches burst arrays into sub-swath image (pass-through for single-burst `.SAFE`) |
| **05** | `step_05_thermal_noise.py` | Subtracts thermal noise floor using ESA noise LUT; clips at zero |
| **06** | `step_06_valid_mask.py` | Builds per-pixel valid mask from `firstValidSample`/`lastValidSample` in annotation XML |
| **07** | `step_07_land_sea_mask.py` | Interpolates GCPs → lat/lon grid, applies ROI bbox and optional land polygon mask |
| **08** | `step_08_terrain_correction.py` | Inverse GCP mapping + bilinear interpolation → WGS84 GeoTIFF |
| **09** | `step_09_to_db.py` | `10 × log10(sigma0)`, clips to `[−30, 0]` dB, writes final GeoTIFF |

**SAR output:** `data/processed/step_09_final/{scene_id}_sigma0_dB.tif`
- Single-band float32 GeoTIFF, EPSG:4326
- Range: −30 to 0 dB (ocean VV backscatter)
- Nodata: −9999.0

### Mosaic Pipeline (Steps 10–15)

The mosaic pipeline continues from the SAR pipeline output (`step_09_final/`) and produces Cloud-Optimized GeoTIFF mosaics and ML-ready image chips.

**Run:**
```bash
# Run steps 10-15 (mosaic pipeline)
python pipeline/run_pipeline.py --from-step 10

# Run a specific mosaic group
python pipeline/run_pipeline.py --from-step 10 --scene mosaic_20260307

# Run only specific mosaic steps
python pipeline/run_pipeline.py --steps 13,14,15
```

| Step | File | What it does |
|------|------|--------------|
| **10** | `step_10_mosaic_inventory.py` | Groups step_09 GeoTIFFs by date → `mosaic_inventory.json` |
| **11** | `step_11_footprint_analysis.py` | Computes valid-data footprints and pairwise overlaps |
| **12** | `step_12_align.py` | Reprojects scenes to common grid (0.0001° spacing) → aligned TIFs + VRT |
| **13** | `step_13_mosaic.py` | Merges scenes → Cloud-Optimized GeoTIFF (COG) |
| **14** | `step_14_qa.py` | Statistics, gap detection, histogram → `qa_report.json` |
| **15** | `step_15_tile.py` | 640×640 chips with stride 512 → ML-ready tiles |

**Final output:** `data/processed/step_15_tiles/{mosaic_id}/images/*.tif` — 640×640 float32 chips with `labels/*.txt` (empty YOLO format).

### Intermediate Formats

| Format | Steps | Reason |
|--------|-------|--------|
| `.json` | 00–02 | Human-readable metadata and manifests |
| `.npz` | 03–07 | Compressed numpy: fast I/O for large float32 arrays in slant-range geometry |
| `.npy` | 06–07 | Single boolean/float masks and coordinate grids |
| `.tif` | 08–09 | Geographic coordinates embedded; GIS-compatible |

---

## Configuration

`config/pipeline_config.yaml` is the single source of truth:

```yaml
paths:
  raw_dir:       "data/raw/sentinel1"
  orbits_dir:    "data/orbits"
  dem_path:      "data/dem/copernicus_dem_30m_north_sea.tif"
  masks_dir:     "data/masks"
  processed_dir: "data/processed"

roi:
  min_lon: 1.5
  max_lon: 4.5
  min_lat: 51.0
  max_lat: 55.0

sar:
  subswaths:               ["IW1", "IW2", "IW3"]
  polarizations:           ["VV"]
  calibration_output:      "sigma0"   # sigma0 | beta0 | gamma0
  thermal_noise_algorithm: "ESA"      # ESA | NERSC

terrain_correction:
  output_crs:     "EPSG:4326"
  output_spacing: 0.001               # degrees (~100 m)

db_conversion:
  clip_min_db: -30.0
  clip_max_db:   0.0
  nodata:      -9999.0

valid_mask:
  border_erosion_pixels: 0
```

---

## Standalone Preprocessing Modules

`src/preprocessing/` modules can be used independently of the pipeline:

### Amplitude extraction

Reads raw SLC TIFFs, computes amplitude, saves a 2-band TIFF (band 1 = amplitude, band 2 = intensity in dB):

```python
from src.preprocessing.amplitude import amplitude
amplitude().run()
# Output: data/amplitude/{scene_stem}.tiff
```

### Geocoding

Reads amplitude TIFFs from `data/amplitude/`, geocodes using annotation XML GCPs, saves cropped 2-band GeoTIFFs:

```python
from src.preprocessing.geocoding import geocoding
geocoding().run()
# Output: data/processed/{scene_stem}.tiff
```

---

## Image Detection (cv2 blob detection)

A standalone OpenCV-based blob detector lives in `image_detection/`. It reads a GeoTIFF, finds bright returns (potential ships), and writes a GeoJSON file you can drag straight into QGIS.

```bash
cd image_detection
make           # runs python main.py
make clean     # removes data/cv2detections/
```

**Input:** any `.tiff` / `.tif` in `image_detection/data/image/`

**Output:** `image_detection/data/cv2detections/<image_stem>_detections.geojson`
- One Point feature per detection, located at the blob centroid
- Properties: `area_px`, `bbox_x`, `bbox_y`, `bbox_w`, `bbox_h`
- CRS matches the source image — QGIS reprojects automatically

**Tuning** (edit the constants at the top of `main.py`):

| Constant | Default | Effect |
|----------|---------|--------|
| `THRESHOLD` | `200` | Pixel brightness cutoff (0–255); lower → more detections |
| `MIN_AREA_PX` | `5` | Minimum blob size; raise to suppress speckle noise |

---

## Testing

```bash
# Run all tests
pytest

# With coverage
pytest --cov=src --cov-report=term-missing

# Only downloader tests
pytest tests/downloader/

# Lint and format check
ruff check .
ruff format --check .
```

### Via Docker (no local Python required)

```bash
docker build -f docker/Dockerfile.test -t ship-detection-test .
docker run --rm ship-detection-test
```

The container runs `ruff check`, `ruff format --check`, then `pytest --cov` in order. Non-zero exit on any failure.

---

## Research Notes

Algorithm decisions are documented in `research/`:

| File | Topic |
|------|-------|
| `pipeline_plan.md` | Full pipeline architecture and step-by-step specification |
| `slc_noise_valid_region.md` | Noise sources in IW SLC and valid pixel masking |
| `slc_geocoding_pixel_coordinates.md` | GCP interpolation vs Range-Doppler geocoding |
| `vv_polarization_ship_detection.md` | Why VV is preferred for ship detection |
| `land_sea_mask.md` | Land/sea classification approach |
| `ml_ship_detection_strategy.md` | ML-based detection planning |
| `ais_data_download.md` | AIS vessel data sourcing for ground truth |
