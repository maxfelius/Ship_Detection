# SLC Coregistration: Theory, Coordinate Grids, and Python Tools

## What Is Coregistration?

**Coregistration** is the process of aligning two or more SAR SLC images so that each pixel in one image corresponds to the exact same ground point in another image. Without coregistration, the same physical target appears at slightly different pixel positions across acquisitions due to:

- Slight differences in satellite orbit trajectory
- Different viewing angles between passes
- Atmospheric propagation delays
- Earth rotation effects

Coregistration is a prerequisite for any multi-temporal SAR analysis: **InSAR** (interferometry), **coherence estimation**, **change detection**, and **time-series analysis** all require pixel-level alignment across acquisitions. Even for non-interferometric applications (e.g., comparing backscatter over time), coregistration ensures spatial consistency.

The image used as the spatial reference is called the **master** (or reference). All other images are **slaves** (or secondaries) that are resampled to align with the master.

---

## Why SLC Coregistration Is Especially Challenging

### General SAR Challenges

SLC data is in slant-range geometry (not map-projected), so pixels are indexed by radar range time and azimuth time — not by geographic coordinates. Even small orbit differences between passes translate to pixel-level offsets that must be estimated and corrected.

The required accuracy is extreme: for interferometry, a **1/1000 pixel misregistration** already introduces measurable phase errors. Standard image co-registration (e.g., cross-correlation) achieves ~1/10 pixel, which is insufficient for interferometric use.

### Sentinel-1 TOPS Mode: Extra Complexity

Sentinel-1 operates in **IW (Interferometric Wide) TOPS mode**, which introduces unique coregistration challenges not present in traditional stripmap SAR:

In TOPS mode, the antenna is **electronically steered in the azimuth direction** across each burst, causing a continuously varying Doppler centroid within a burst. This means:

1. **Each burst has its own Doppler history** — the phase ramp across a burst is non-linear.
2. **Burst boundaries** create discontinuities in the phase that must be handled explicitly.
3. **Azimuth coregistration accuracy requirements are stricter** than for stripmap: a 1/1000 pixel misalignment in azimuth introduces a phase ramp across the burst that grows from zero at the burst center to a maximum at the edges.

The conventional cross-correlation technique alone is insufficient for TOPS SLC coregistration. The gold standard is the **Enhanced Spectral Diversity (ESD)** method [1].

---

## The Coregistration Process: Step by Step

### Step 1: Geometric Coregistration

Using the orbit state vectors (satellite position and velocity at each moment) and a DEM, the **geometric offset** between master and slave is computed for every pixel via the Range-Doppler equations. This provides an initial coarse alignment — typically accurate to ~0.1–1 pixel.

Tools: SNAP `Back-Geocoding` operator, ISCE2 `geo2rdr`

### Step 2: Amplitude Cross-Correlation (Fine Offset)

Window-based **normalized cross-correlation** (NCC) is computed on patches of the master and slave intensity images. The shift that maximizes correlation gives a refined estimate of range and azimuth offsets, achievable to ~1/10 pixel.

This step corrects residual geometric offsets not captured by orbit metadata alone.

### Step 3: Enhanced Spectral Diversity (ESD) — TOPS-specific

ESD is the critical step unique to TOPS/IW SLC coregistration. It uses the **burst overlaps** — the small regions at the boundary between adjacent bursts where the same ground patch is imaged twice — to estimate the residual azimuth misregistration with sub-millimetric precision.

The idea: In a burst overlap, the same pixel was observed at two slightly different azimuth times. A misregistration in azimuth causes a **differential phase** in this overlap region. By forming a **differential interferogram** in the overlap and measuring its phase, the azimuth offset can be estimated to much better than 1/1000 pixel accuracy [2].

The full TOPS coregistration workflow:
1. De-ramp the slave image (remove the TOPS azimuth FM rate phase)
2. Apply geometric offsets from orbits
3. Refine with cross-correlation
4. Apply ESD to correct residual azimuth offset
5. Re-ramp (restore the TOPS phase ramp)
6. Resample slave to master grid

### Step 4: Resampling

Once offsets are known, the slave image is **resampled** (interpolated) onto the master pixel grid using the computed offset polynomial — typically using sinc interpolation to preserve the complex phase.

---

## Finding the Coordinate Grid: Geolocation in SLC Products

SLC data has no direct geographic coordinates per pixel — it is in radar geometry (range time × azimuth time). There are two levels at which coordinates can be retrieved:

### Level 1: Geolocation Grid (Tie-Point Grid)

Sentinel-1 SLC products (in `.SAFE` format) include an **XML annotation file** for each sub-swath and polarization at:

```
S1A_IW_SLC__*.SAFE/
  annotation/
    s1a-iw1-slc-vv-*.xml   ← annotation for IW1 sub-swath, VV
    s1a-iw2-slc-vv-*.xml
    s1a-iw3-slc-vv-*.xml
```

Each annotation XML contains a `<geolocationGrid>` section with a sparse matrix of **geolocation grid points (GCPs)**. Each GCP contains:

```xml
<geolocationGridPoint>
  <azimuthTime>2021-05-01T10:23:45.123456</azimuthTime>
  <slantRangeTime>0.005370123</slantRangeTime>
  <line>0</line>          ← pixel row in the SLC image
  <pixel>0</pixel>        ← pixel column
  <latitude>51.234567</latitude>
  <longitude>4.567890</longitude>
  <height>12.3</height>
  <incidenceAngle>32.4</incidenceAngle>
  <elevationAngle>57.6</elevationAngle>
</geolocationGridPoint>
```

The GCPs are typically spaced every ~500 pixels in both range and azimuth. To get coordinates for **any pixel**, you **interpolate** (bilinear or RectBivariateSpline) from the GCP grid using the pixel's (line, pixel) index [3].

This is a fast approximate approach — accuracy is typically within a few meters on flat terrain, but degrades over rugged topography where actual elevation differs from the DEM used to generate the GCPs.

### Level 2: Full Range-Doppler Geocoding (Precise)

For precise coordinates at any pixel, the **Range-Doppler equations** are solved directly:

1. Get orbit state vectors at the azimuth time of the pixel.
2. Use the slant range (from the pixel's range index × range sampling interval) and the Doppler equation to compute the 3D ground position.
3. Intersect with the DEM to get the height, then project to lat/lon.

This is what SNAP's terrain correction does internally. Python tools like `sarsen`, `isce2`, and `s1-reader` implement this computation.

### The Coordinate Axes in SLC Data

| Axis | Unit | Description |
|---|---|---|
| Azimuth (rows) | UTC time (seconds / datetime) | Time at which each line was acquired |
| Range (columns) | Two-way travel time (seconds) | Slant distance to target |

Converting from pixel (line, pixel) to physical coordinates:

```
azimuth_time = first_line_utc + line × azimuth_time_interval
slant_range_time = slant_range_near_edge + pixel × range_sampling_interval
```

Both `azimuth_time_interval` and `range_sampling_interval` are in the annotation XML metadata.

---

## Python Packages and Tools

### 1. `xarray-sentinel` — Reading SLC and Coordinate Grids

**GitHub**: [bopen/xarray-sentinel](https://github.com/bopen/xarray-sentinel)
**PyPI**: `pip install xarray-sentinel`

The most Pythonic way to read Sentinel-1 SLC data. Built on xarray, it reads SLC swaths and individual bursts with proper azimuth_time and slant_range_time coordinates.

Key capabilities:
- Reads GRD, SLC swath, and SLC burst data as xarray Datasets
- Provides `gcp` dataset from the geolocation grid (lat, lon, height per pixel)
- Provides orbit, calibration, and Doppler metadata
- Supports SAFE format on disk, on S3, or other fsspec-compatible storage

```python
import xarray as xr

# Open full IW1 sub-swath
ds = xr.open_dataset("S1A_IW_SLC.SAFE", engine="sentinel-1", group="IW1/VV")

# Access the geolocation grid (tie points)
gcp = xr.open_dataset("S1A_IW_SLC.SAFE", engine="sentinel-1", group="IW1/VV/gcp")
# gcp contains: latitude, longitude, height indexed by (azimuth_time, slant_range_time)

# Open a specific burst
burst = xr.open_dataset("S1A_IW_SLC.SAFE", engine="sentinel-1", group="IW1/VV/burst_0")
```

---

### 2. `sarsen` — SAR Geocoding and Terrain Correction

**GitHub**: [bopen/sarsen](https://github.com/bopen/sarsen)
**PyPI**: `pip install sarsen`

Built on top of `xarray-sentinel`, sarsen performs full Range-Doppler geocoding for Sentinel-1 products. It computes accurate per-pixel coordinates by solving the Range-Doppler equations with DEM integration. Supports Dask for out-of-core/distributed processing.

Key capabilities:
- Geometric terrain correction (geocoding) for SLC and GRD
- Radiometric terrain correction (gamma flattening)
- Computes accurate lat/lon for every SLC pixel
- Dask-native, cloud-compatible via fsspec

```python
import sarsen

# Terrain correct and geocode a Sentinel-1 GRD or SLC product
sarsen.terrain_correction(
    product_path="S1A_IW_SLC.SAFE",
    measurement_group="IW1/VV",
    dem_urlpath="copernicus_dem_30m.tif",
    output_urlpath="geocoded_output.tif"
)
```

---

### 3. `isce-framework/s1-reader` — Burst-Level SLC Reader

**GitHub**: [isce-framework/s1-reader](https://github.com/isce-framework/s1-reader)
**PyPI**: `pip install s1-reader`

Developed by the ISCE (InSAR Scientific Computing Environment) team at JPL/Caltech. Provides low-level access to individual SLC bursts with full metadata including orbit state vectors, burst boundaries, and per-pixel geolocation. Used as the I/O layer for the ISCE3 framework.

Key capabilities:
- Load individual bursts by sub-swath, burst index, and polarization
- Access burst-level geolocation grid and orbit state vectors
- Designed to interface with ISCE3 for coregistration pipelines

---

### 4. `ISCE2` — Reference Coregistration and InSAR Framework

**GitHub**: [isce-framework/isce2](https://github.com/isce-framework/isce2)

The JPL InSAR Scientific Computing Environment, version 2. The most complete open-source implementation of Sentinel-1 TOPS coregistration including full ESD. The `topsStack` workflow automates coregistration of a stack of Sentinel-1 SLC acquisitions.

Coregistration pipeline (`topsStack`):
1. `stackSentinel.py` — generates all the processing steps for the stack
2. Per-pair coregistration using geometry (`geo2rdr`) + ESD
3. Resampling to the reference geometry
4. Interferogram formation, filtering, unwrapping

```bash
# Example topsStack coregistration workflow
stackSentinel.py \
  -s /path/to/SLC_directory \
  -d /path/to/DEM \
  -o /path/to/orbits \
  -c 16 \           # number of connections per date
  --coregistration NESD  # Network ESD (most accurate)
```

**Note**: ISCE2 requires C/Fortran extensions and is harder to install than pure-Python packages. Installation via conda is recommended.

---

### 5. `pyroSAR` — Workflow Automation wrapping SNAP/GAMMA

**GitHub**: [johntruckenbrodt/pyroSAR](https://github.com/johntruckenbrodt/pyroSAR)
**PyPI**: `pip install pyroSAR`

A Python framework for organizing and processing large SAR datasets. It wraps ESA SNAP and the commercial GAMMA processor with a Python API, managing metadata in a SQLite database. Useful for running SNAP's coregistration and terrain correction operators programmatically.

Key capabilities:
- Database-based organization of SAR scenes
- Python API to SNAP's Graph Processing Tool (GPT)
- Automated processing chains including coregistration, terrain correction
- Does not implement the algorithms itself — delegates to SNAP or GAMMA

---

### 6. `eo_tools` — End-to-End Sentinel-1 InSAR in Python

**GitHub**: [odhondt/eo_tools](https://github.com/odhondt/eo_tools)

A Python toolbox for downloading and processing Sentinel-1 SLC data end-to-end, including interferometric processing. Implements TOPS processing steps (deburst, coregistration) natively in Python without requiring SNAP.

Key capabilities:
- Download Sentinel-1 SLC from Copernicus Data Space
- TOPS SLC processing: deburst, multilook, coregistration
- Interferogram formation and coherence estimation
- Integrates with DEM data for geocoding

---

### 7. `MintPy` — InSAR Time-Series Analysis

**GitHub**: [insarlab/MintPy](https://github.com/insarlab/MintPy)
**PyPI**: `pip install mintpy`

MintPy (Miami INsar Time-series software in PYthon) reads already-coregistered and unwrapped interferogram stacks and performs time-series analysis. It is the downstream consumer of ISCE2/HyP3 coregistration outputs.

Input formats supported: ISCE, HyP3, GAMMA, SNAP, ARIA, ROI\_PAC, GMTSAR

---

### 8. ESA SNAP (via `snappy` or `snapista`)

ESA's SNAP toolbox implements all standard Sentinel-1 coregistration operators:

| SNAP Operator | Purpose |
|---|---|
| `Back-Geocoding` | Geometric coregistration of two SLC images |
| `Enhanced-Spectral-Diversity` | ESD azimuth refinement |
| `TOPSAR-Deburst` | Remove burst boundaries |
| `Interferogram` | Form interferogram after coregistration |

SNAP can be scripted via the **Graph Processing Tool (GPT)** from the command line, or wrapped via `pyroSAR`. A pure Python interface `snapista` also exists for building SNAP graphs in Python.

---

## Summary: Which Tool for Which Task?

| Task | Recommended Tool |
|---|---|
| Read SLC bursts + geolocation grid | `xarray-sentinel` |
| Accurate per-pixel lat/lon from SLC | `sarsen` or ISCE2 `geo2rdr` |
| Full TOPS coregistration with ESD | ISCE2 `topsStack` |
| Quick coregistration via SNAP GUI/GPT | ESA SNAP + `pyroSAR` |
| End-to-end InSAR in pure Python | `eo_tools` |
| Post-coregistration time series | `MintPy` |
| Low-level burst metadata access | `s1-reader` (ISCE3 ecosystem) |

---

## Practical Note: Coordinate Grid for Ship Detection

For ship detection from SLC, full coregistration (with ESD) is only needed if you are computing coherence or interferometric features between two passes. For single-image amplitude-based detection:

1. Use `xarray-sentinel` to read the burst and its GCP grid.
2. Bilinearly interpolate the GCP lat/lon onto the full pixel grid.
3. For higher accuracy over coastal terrain, use `sarsen` for full Range-Doppler geocoding.

Alternatively, go through the SLC → GRD preprocessing chain (deburst → multilook → terrain correction in SNAP or pyroSAR) which produces a map-projected image with standard geographic coordinates readable by GDAL/rasterio.

---

## References

[1] Fattahi, H., et al. *Investigations on the Coregistration of Sentinel-1 TOPS with the Conventional Cross-Correlation Technique*. Remote Sensing, 10(9), 1405, 2018. [https://www.mdpi.com/2072-4292/10/9/1405](https://www.mdpi.com/2072-4292/10/9/1405)

[2] ESA SNAP. *Enhanced Spectral Diversity Operator*. [https://step.esa.int/main/wp-content/help/versions/11.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.sentinel1.ui/operators/SpectralDiversityOp.html](https://step.esa.int/main/wp-content/help/versions/11.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.sentinel1.ui/operators/SpectralDiversityOp.html)

[3] ESA. *Guide to Sentinel-1 Geocoding*. [https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf](https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf)

[4] ISCE2 topsStack README. [https://github.com/isce-framework/isce2/blob/main/contrib/stack/topsStack/README.md](https://github.com/isce-framework/isce2/blob/main/contrib/stack/topsStack/README.md)

[5] xarray-sentinel GitHub. [https://github.com/bopen/xarray-sentinel](https://github.com/bopen/xarray-sentinel)

[6] sarsen GitHub. [https://github.com/bopen/sarsen](https://github.com/bopen/sarsen)

[7] s1-reader GitHub (ISCE framework). [https://github.com/isce-framework/s1-reader](https://github.com/isce-framework/s1-reader)

[8] pyroSAR GitHub. [https://github.com/johntruckenbrodt/pyroSAR](https://github.com/johntruckenbrodt/pyroSAR)

[9] eo_tools GitHub. [https://github.com/odhondt/eo_tools](https://github.com/odhondt/eo_tools)

[10] MintPy GitHub. [https://github.com/insarlab/MintPy](https://github.com/insarlab/MintPy)

[11] Grandin, R. *Interferometric Processing of SLC Sentinel-1 TOPS Data*. ESA Living Planet Symposium, 2016. [https://proceedings.esa.int/files/116.pdf](https://proceedings.esa.int/files/116.pdf)
