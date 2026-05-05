# Claude Agent Guide — Ship Detection Repo

This file explains the repo conventions, architecture, and how to write code that fits the existing patterns.

---

## Project in One Sentence

A 10-step Python pipeline that turns raw Sentinel-1 IW SLC burst `.SAFE` directories into geocoded, calibrated, noise-corrected GeoTIFFs, suitable for ML-based ship detection.

---

## Key Facts

- Python 3.13+, no frameworks. Dependencies: `numpy`, `scipy`, `rasterio`, `geopandas`, `pyyaml`.
- All pipeline parameters live in `config/pipeline_config.yaml`. Never hardcode paths or ROI values.
- Data never goes in git. Only folder structure (`.gitkeep`) is tracked. All actual data is gitignored.
- Linter: `ruff`. Run `ruff check .` before considering code done. Line length limit: 100.
- Tests: `pytest`. Test files live in `tests/`, mirroring `src/` structure.

---

## Two Distinct Code Areas

### 1. `src/` — Reusable modules

Independent, importable classes. Used in notebooks and by other code. Follow the **class pattern** below.

- `src/downloader/` — Download bursts from Copernicus Data Space API
- `src/preprocessing/amplitude.py` — Extract amplitude from raw SLC TIFFs
- `src/preprocessing/geocoding.py` — GCP-based geocoding

### 2. `pipeline/` — Processing pipeline

16 sequential steps (00–15), each a standalone Python file. Used only by the orchestrator `run_pipeline.py`. Follow the **step module pattern** below.

Steps 00–09 are the SAR processing pipeline (slant-range calibration → geocoded GeoTIFF → dB output).
Steps 10–15 are the mosaic pipeline (inventory → align → COG merge → QA → ML chips).

---

## Class Pattern (`src/`)

All `src/` classes follow the same structure — see `src/preprocessing/amplitude.py` or `src/downloader/download_data.py` as canonical examples:

```python
# 1. Module-level path constants (easy to see and change at a glance)
RAW_PATH = Path(__file__).resolve().parent.parent.parent / "data/raw/sentinel1"
OUTPUT_PATH = Path(__file__).resolve().parent.parent.parent / "data/something"

class MyClass:
    # 2. Class attributes reference the module constants
    raw_path = RAW_PATH
    output_path = OUTPUT_PATH

    # 3. set_data() accepts optional overrides via kwargs
    def set_data(self, **kwargs):
        known_keys = {"raw_path", "output_path"}
        if kwargs.get("raw_path") is not None:
            self.raw_path = Path(kwargs["raw_path"])
        if kwargs.get("output_path") is not None:
            self.output_path = Path(kwargs["output_path"])
        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    # 4. Private helpers prefixed with _
    def _find_safe_dirs(self) -> list[Path]: ...
    def _process(self, safe_dir: Path) -> None: ...

    # 5. Public entry point: run() calls set_data then delegates
    def run(self, **kwargs) -> None:
        self.set_data(**kwargs)
        safe_dirs = self._find_safe_dirs()
        for safe_dir in safe_dirs:
            self._process(safe_dir)
```

**Rules:**
- Path defaults are always module-level constants (`RAW_PATH`, `AMPLITUDE_PATH`, etc.), not inline strings.
- `run()` accepts `**kwargs` and passes them to `set_data()` — no mandatory arguments.
- Never use positional arguments for paths. Always `**kwargs`.
- Log with `logger.debug` for detail, `logger.info` for milestones, `logger.warning` for non-fatal issues.

---

## Step Module Pattern (`pipeline/`)

Each pipeline step is a module with a single `run()` function:

```python
# pipeline/step_NN_name.py

import logging
from pathlib import Path
import yaml  # only if needed beyond what's passed in config

logger = logging.getLogger(__name__)

STEP_DIR = "step_NN_name"   # output subdirectory name

def run(config: dict, scene_filter: str | None = None, force: bool = False):
    """
    One-line description.

    Reads from: data/processed/step_NN-1_.../
    Writes to:  data/processed/step_NN_name/
    """
    proj_root = Path(__file__).resolve().parent.parent
    processed_dir = proj_root / config["paths"]["processed_dir"]
    out_dir = processed_dir / STEP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load inputs from previous step
    prev_dir = processed_dir / "step_NN-1_previous"
    input_files = sorted(prev_dir.glob("*.json"))  # or .npz, .npy, etc.

    results = []
    for f in input_files:
        # Optional: filter to matching scene
        if scene_filter and scene_filter not in f.stem:
            continue

        out_path = out_dir / (f.stem + "_output.npz")

        # Idempotency check
        if out_path.exists() and not force:
            logger.info("Skipping %s (already exists)", out_path.name)
            results.append(out_path)
            continue

        # ... do work ...

        results.append(out_path)

    return results
```

**Rules:**
- The function signature is always `run(config: dict, scene_filter=None, force=False)`.
- Always check if output exists and skip unless `force=True`.
- Always filter by `scene_filter` if it is not None.
- Use `pipeline/utils/io.py` helpers (`save_npz`, `load_npz`, `save_json`, `load_json`, `save_geotiff`) — don't write your own file I/O.
- Use `pipeline/utils/metadata.py` helpers for locating annotation/calibration/noise XMLs and measurement TIFFs inside `.SAFE` directories.
- Return a list of output paths (the orchestrator counts them for logging).

---

## Utility Helpers

### `pipeline/utils/io.py`

```python
from pipeline.utils.io import load_json, save_json, load_npz, save_npz, save_geotiff

# JSON
manifest = load_json(path)
save_json(path, {"key": "value"})

# Numpy compressed
data = load_npz(path)          # returns dict-like npz object
save_npz(path, sigma0=arr, azimuth_time=t)

# GeoTIFF
save_geotiff(path, array, transform, crs="EPSG:4326", nodata=-9999.0)
```

### `pipeline/utils/metadata.py`

```python
from pipeline.utils.metadata import (
    parse_safe_name,
    get_annotation_xml,
    get_calibration_xml,
    get_noise_xml,
    get_measurement_tiff,
)

meta = parse_safe_name("S1C_SLC_20260307T060504_015782_IW1_VV_055012.SAFE")
# meta = {"mission": "S1C", "date": "20260307", "subswath": "IW1", ...}

xml_path  = get_annotation_xml(safe_dir)    # annotation/s1a-iw1-slc-vv-*.xml
cal_path  = get_calibration_xml(safe_dir)   # annotation/calibration/calibration-*.xml
noise_path = get_noise_xml(safe_dir)        # annotation/calibration/noise-*.xml
tiff_path  = get_measurement_tiff(safe_dir) # measurement/*.tiff
```

---

## Data Flow Between Steps

Steps 03–07 pass data as `.npz` files (slant-range geometry, no CRS). Step 08 is where geographic coordinates first appear (GeoTIFF output). This separation is intentional — don't add CRS/transforms before step 08.

```
data/raw/sentinel1/*.SAFE
    │
    ├─ step_00 → manifest.json
    ├─ step_01 → *_burst_selection.json
    ├─ step_02 → *_orbit_status.json
    ├─ step_03 → *_sigma0.npz         (float32, slant-range)
    ├─ step_04 → *_debursted.npz
    ├─ step_05 → *_denoised.npz
    ├─ step_06 → *_valid.npz + *_valid_mask.npy
    ├─ step_07 → *_sea.npz + *_lat_grid.npy + *_lon_grid.npy + *_sea_mask.npy
    ├─ step_08 → *_sigma0_geocoded.tif  (GeoTIFF, EPSG:4326)
    └─ step_09 → *_sigma0_dB.tif       (final, clipped to [-30, 0] dB)
```

---

## Sentinel-1 .SAFE Structure

The `.SAFE` directories in this repo are **burst-level** (one burst, one sub-swath, one polarization — not full scenes). Key paths within each `.SAFE`:

```
{scene}.SAFE/
├── manifest.safe                              ← footprint bounding box
├── annotation/
│   └── s1{x}-iw{n}-slc-{pol}-*.xml           ← GCPs, burst timing, valid sample ranges
│   └── calibration/
│       ├── calibration-s1{x}-iw{n}-slc-*.xml ← sigma0/beta0/gamma0 LUTs
│       └── noise-s1{x}-iw{n}-slc-*.xml       ← thermal noise LUTs
└── measurement/
    └── s1{x}-iw{n}-slc-{pol}-*.tiff          ← complex (or I/Q) pixel data
```

---

## Common Patterns

### Reading a complex SLC TIFF

```python
import rasterio, numpy as np

with rasterio.open(tiff_path) as ds:
    if ds.count == 2:                          # separate I and Q bands
        I = ds.read(1).astype(np.float32)
        Q = ds.read(2).astype(np.float32)
        amplitude = np.sqrt(I**2 + Q**2)
    else:                                      # complex single band
        amplitude = np.abs(ds.read(1).astype(np.complex64))
```

### Parsing GCPs from annotation XML

```python
from xml.etree import ElementTree

tree = ElementTree.parse(annotation_xml)
root = tree.getroot()
for gp in root.findall(".//geolocationGridPoint"):
    line  = float(gp.findtext("line"))
    pixel = float(gp.findtext("pixel"))
    lat   = float(gp.findtext("latitude"))
    lon   = float(gp.findtext("longitude"))
```

### Intensity in dB

```python
intensity_db = 10 * np.log10(amplitude**2 + 1e-10)   # +1e-10 avoids log(0)
```

### GCP-based inverse geocoding (slant-range → lat/lon grid)

```python
from scipy.interpolate import griddata
from scipy.ndimage import map_coordinates

geo_pts = np.column_stack([gcp_lats, gcp_lons])
in_rows = griddata(geo_pts, gcp_rows, out_pts, method="linear")
in_cols = griddata(geo_pts, gcp_cols, out_pts, method="linear")
dst_data = map_coordinates(amplitude, [in_rows, in_cols], order=1, mode="constant", cval=0.0)
```

---

## What NOT to Do

- Don't add `__init__.py` imports that re-export everything — import directly from the module file.
- Don't hardcode paths inside functions or classes — use module-level constants.
- Don't add mandatory `__init__` arguments to `src/` classes — use `set_data(**kwargs)` pattern.
- Don't introduce CRS/transforms before step 08 in the pipeline.
- Don't use `griddata` with `method="nearest"` for geocoding — use `"linear"` (avoids extrapolation artifacts).
- Don't commit data files, credentials, or `.env` files.
- Don't skip `ruff check` — the CI Docker image will fail.

---

## Mosaic Pipeline (Steps 10–15)

Steps 10–15 live in `pipeline/` alongside steps 00–09. They follow the identical step module pattern with one extra convention: **they load `config/mosaic_config.yaml` internally** rather than receiving mosaic parameters from the orchestrator config dict.

```python
# Inside each mosaic step run() function:
mosaic_config_path = proj_root / "config" / "mosaic_config.yaml"
with open(mosaic_config_path) as f:
    mcfg = yaml.safe_load(f)
```

The orchestrator config (`pipeline_config.yaml`) still provides `paths.processed_dir`.

### COG Creation Pattern

Manual COG creation (rio-cogeo is not available) — used in step_13:

```python
# 1. Write data to a temp GeoTIFF
with rasterio.open(tmp_path, "w", **profile) as dst:
    dst.write(data, 1)

# 2. Build overviews on the temp file
with rasterio.open(tmp_path, "r+") as dst:
    dst.build_overviews([2, 4, 8, 16, 32], Resampling.average)

# 3. Copy to final path with COG profile (embeds overviews)
rasterio.shutil.copy(str(tmp_path), str(final_path),
    compress="DEFLATE", tiled=True, blockxsize=512, blockysize=512,
    copy_src_overviews=True)
```

### scene_filter for Steps 10–15

For steps 10–15, the `scene_filter` parameter filters on **mosaic_id** (e.g. `"mosaic_20260307"`), not on individual scene filenames. This is because these steps operate on mosaic groups, not individual scenes.

### Output Directories

| Step | Output directory |
|------|-----------------|
| 10 | `data/processed/step_10_mosaic_inventory/` |
| 11 | `data/processed/step_11_footprint_analysis/` |
| 12 | `data/processed/step_12_align/{mosaic_id}/` |
| 13 | `data/processed/step_13_mosaic/` |
| 14 | `data/processed/step_14_qa/` |
| 15 | `data/processed/step_15_tiles/{mosaic_id}/` |

---

## Research Documentation

Any research done during a session (literature review, algorithm investigation, API exploration, parameter tuning analysis, etc.) must be written up and saved in the `research/` folder at the project root.

**When to write a research note:** Any time you investigate a topic, compare approaches, or reach a conclusion that influenced a code or design decision.

**File naming:** `research/YYYYMMDD_short_topic_description.md` (e.g. `research/20260502_thermal_noise_correction_options.md`).

**Required sections in each research note:**

```markdown
# <Topic>

**Date:** YYYY-MM-DD
**Context:** One sentence on why this was investigated.

## Summary

2–5 bullet points covering the key findings.

## Outcome / Decision

What was decided or implemented as a result of this research.

## References

Links or citations consulted (if any).
```

**Rules:**
- Write the note before ending the session — don't defer it.
- Keep it factual and concise; this is a record for future sessions, not a tutorial.
- If research led to no action, still document it with `Outcome: No change — reason X`.

---

## Adding a New Pipeline Step

1. Create `pipeline/step_NN_name.py` following the step module pattern above.
2. Add it to the `STEPS` list in `pipeline/run_pipeline.py`.
3. Create the output directory entry in `data/processed/` (add a `.gitkeep`).
4. Update `README.md` to include the step in the table.

## Adding a New `src/` Module

1. Create the file in the appropriate `src/` subdirectory.
2. Follow the class pattern (module-level constants, `set_data`, `run`).
3. Add unit tests in `tests/` mirroring the `src/` path.
4. Import directly — no need to update `__init__.py` files (they are empty).
