# SLC Geocoding: Finding the Coordinates of Each Pixel

## The Problem

A Sentinel-1 SLC image has **no geographic coordinates baked in**. Pixels are indexed by:
- **Row (line)**: azimuth time — the UTC moment the satellite transmitted the pulse for that row
- **Column (pixel/sample)**: slant-range time — the two-way travel time of the radar pulse to that column

To go from `(row, col)` to `(lat, lon)`, you need to geocode the image. There are two approaches, trading accuracy for computational cost:

| Approach | Accuracy | Cost | Best for |
|---|---|---|---|
| **GCP interpolation** | ~10–100 m (flat), degrades over terrain | Fast, no DEM needed | Ocean/flat scenes, ship detection |
| **Range-Doppler geocoding** | ~5–15 m | Slow, requires DEM + orbit files | Terrain, InSAR, precise location |

---

## Where Coordinates Live in a Sentinel-1 SLC Product

A Sentinel-1 `.SAFE` product has this structure:

```
S1A_IW_SLC__1SDV_20210501T*.SAFE/
├── manifest.safe                   ← corner bounding box only
├── annotation/
│   ├── s1a-iw1-slc-vv-*.xml        ← IW1 sub-swath, VV polarization
│   ├── s1a-iw1-slc-vh-*.xml
│   ├── s1a-iw2-slc-vv-*.xml
│   └── s1a-iw3-slc-vv-*.xml
├── measurement/
│   ├── s1a-iw1-slc-vv-*.tiff       ← actual complex pixel data
│   └── ...
└── support/
```

**The annotation XML is the key file.** It contains:

### 1. Geolocation Grid (`<geolocationGrid>`)

A sparse grid of **Ground Control Points (GCPs)** spaced approximately every 500–1000 pixels in both range and azimuth. Each GCP maps a pixel position to a geographic coordinate:

```xml
<geolocationGridPoint>
  <azimuthTime>2021-05-01T10:23:45.123456</azimuthTime>
  <slantRangeTime>0.005370123</slantRangeTime>
  <line>0</line>          <!-- row index in SLC image -->
  <pixel>0</pixel>        <!-- column index in SLC image -->
  <latitude>51.2345</latitude>
  <longitude>4.5678</longitude>
  <height>12.3</height>
  <incidenceAngle>32.4</incidenceAngle>
</geolocationGridPoint>
```

A typical IW SLC sub-swath has a ~20×20 grid of GCPs. To get coordinates for every pixel, you **interpolate** this sparse grid.

### 2. Orbit State Vectors (`<orbitList>`)

Satellite position and velocity vectors (in ECF/ECEF coordinates) at regular time intervals. Required for full Range-Doppler geocoding.

### 3. Image Timing Metadata

```xml
<imageAnnotation>
  <imageInformation>
    <productFirstLineUtcTime>2021-05-01T10:23:44.000</productFirstLineUtcTime>
    <azimuthTimeInterval>0.002055556</azimuthTimeInterval>     <!-- seconds per line -->
    <slantRangeTime>0.005370123</slantRangeTime>               <!-- near-range two-way time -->
    <rangePixelSpacing>2.329562</rangePixelSpacing>            <!-- meters per pixel -->
  </imageInformation>
</imageAnnotation>
```

From these you can convert any `(row, col)` to `(azimuth_time, slant_range_time)`:

```
azimuth_time    = first_line_utc + row × azimuth_time_interval
slant_range_s   = slant_range_near_edge + col × (range_pixel_spacing / speed_of_light × 2)
```

---

## Approach 1: GCP Interpolation (Fast, Approximate)

Parse the GCP grid from the annotation XML and use 2D interpolation (bilinear or spline) to map any pixel to lat/lon.

### Manual Python Implementation

```python
import xml.etree.ElementTree as ET
import numpy as np
from scipy.interpolate import RectBivariateSpline

def load_geolocation_grid(annotation_xml_path):
    """Parse geolocation grid points from Sentinel-1 annotation XML."""
    tree = ET.parse(annotation_xml_path)
    root = tree.getroot()

    lines, pixels, lats, lons, heights = [], [], [], [], []

    for pt in root.findall('.//geolocationGridPoint'):
        lines.append(int(pt.find('line').text))
        pixels.append(int(pt.find('pixel').text))
        lats.append(float(pt.find('latitude').text))
        lons.append(float(pt.find('longitude').text))
        heights.append(float(pt.find('height').text))

    lines   = np.array(lines)
    pixels  = np.array(pixels)
    lats    = np.array(lats)
    lons    = np.array(lons)

    # GCPs form a regular grid — get unique axes
    unique_lines  = np.unique(lines)
    unique_pixels = np.unique(pixels)
    n_lines  = len(unique_lines)
    n_pixels = len(unique_pixels)

    # Reshape to 2D grid (n_lines × n_pixels)
    lat_grid = lats.reshape(n_lines, n_pixels)
    lon_grid = lons.reshape(n_lines, n_pixels)

    return unique_lines, unique_pixels, lat_grid, lon_grid


def build_interpolators(annotation_xml_path):
    """Build lat/lon interpolators over the full pixel grid."""
    ul, up, lat_grid, lon_grid = load_geolocation_grid(annotation_xml_path)

    lat_interp = RectBivariateSpline(ul, up, lat_grid, kx=1, ky=1)  # bilinear
    lon_interp = RectBivariateSpline(ul, up, lon_grid, kx=1, ky=1)

    return lat_interp, lon_interp


# Usage: get lat/lon for a single pixel
lat_interp, lon_interp = build_interpolators("annotation/s1a-iw2-slc-vv-*.xml")

row, col = 1500, 3000
lat = lat_interp(row, col)[0, 0]
lon = lon_interp(row, col)[0, 0]
print(f"Pixel ({row}, {col}) → ({lat:.6f}°, {lon:.6f}°)")

# Usage: get lat/lon grid for every pixel in the full image (vectorized)
all_rows = np.arange(image_height)
all_cols = np.arange(image_width)
lat_full = lat_interp(all_rows, all_cols)  # shape: (height, width)
lon_full = lon_interp(all_rows, all_cols)  # shape: (height, width)
```

**Accuracy note**: This is accurate to within ~10–50 m over flat ocean. Over mountainous terrain, the error can reach hundreds of meters because the GCPs in the annotation were generated assuming a reference ellipsoid, not actual terrain elevation.

---

## Approach 2: Range-Doppler Geocoding (Precise)

The full physical model. For each pixel, solve the three Range-Doppler equations:

```
1. Range equation:    |r_sat - r_target|² = (slant_range_time × c/2)²
2. Doppler equation:  f_DC = -2/λ × dot(v_sat - v_target, r_sat - r_target) / |r_sat - r_target|
3. Earth model:       |r_target|² = (R_earth + h_DEM)²  (ellipsoid + DEM)
```

Where:
- `r_sat`, `v_sat` = satellite position and velocity (from orbit state vectors)
- `r_target` = unknown ground position in ECEF coordinates
- `c` = speed of light, `λ` = radar wavelength
- `h_DEM` = terrain height from a DEM at the target location

These three equations are solved iteratively (Newton's method) for each pixel, yielding precise ECEF coordinates that are then converted to lat/lon/height [1].

This is what SNAP's `Terrain-Correction` operator, ISCE2's `rdr2geo`, and `sarsen` all implement under the hood.

---

## Python Tools

### Option A: `xarray-sentinel` — GCPs as xarray Dataset (Recommended Starting Point)

**GitHub**: [bopen/xarray-sentinel](https://github.com/bopen/xarray-sentinel)
**Install**: `pip install xarray-sentinel`

Reads the annotation XML and exposes the GCP grid as an xarray Dataset with proper dimensions. Supports bilinear interpolation via xarray's `.interp_like()`.

```python
import xarray as xr

# Open the GCP dataset for IW2 sub-swath, VV polarization
gcp = xr.open_dataset(
    "S1A_IW_SLC__*.SAFE",
    engine="sentinel-1",
    group="IW2/VV/gcp"
)
# gcp contains: latitude, longitude, height, incidence_angle
# indexed by (azimuth_time, slant_range_time)

# Open the SLC burst
slc = xr.open_dataset(
    "S1A_IW_SLC__*.SAFE",
    engine="sentinel-1",
    group="IW2/VV/burst_4"  # burst index 0–8
)
# slc has dimensions (azimuth_time, slant_range_time)

# Interpolate GCP lat/lon onto every SLC pixel
# (decimating for memory if needed)
slc_decimated = slc.isel(
    azimuth_time=slice(None, None, 100),
    slant_range_time=slice(None, None, 100)
)
gcp_interp = gcp.interp_like(slc_decimated)

# Now assign as coordinates
slc_decimated = slc_decimated.assign_coords(
    latitude=gcp_interp.latitude,
    longitude=gcp_interp.longitude
)
```

---

### Option B: `sarsen` — Full Range-Doppler Geocoding (Accurate)

**GitHub**: [bopen/sarsen](https://github.com/bopen/sarsen)
**Install**: `pip install sarsen`

Performs full per-pixel Range-Doppler geocoding, solving the equations above using orbit state vectors and a DEM. Uses Dask for out-of-core processing. Built on `xarray-sentinel`.

```python
import sarsen

# Compute accurate per-pixel geocoding (returns geocoded backscatter as GeoTIFF)
sarsen.terrain_correction(
    product_path="S1A_IW_SLC__*.SAFE",
    measurement_group="IW2/VV",
    dem_urlpath="copernicus_dem_30m.tif",   # any rasterio-readable DEM
    output_urlpath="geocoded_IW2_VV.tif",
    radiometry="gamma0",                    # or "sigma0"
    interp_method="nearest"
)
# Output is a GeoTIFF with proper CRS — readable by rasterio/GDAL
```

To get a lat/lon array per pixel (without writing to disk):

```python
from sarsen import apps, geocoding
import xarray_sentinel

# Lower-level: compute coordinates for each pixel
ds = xarray_sentinel.open_dataset("S1A_IW_SLC__*.SAFE", group="IW2/VV/burst_4")
# Use sarsen's geocoding module to compute per-pixel positions
```

---

### Option C: `pyroSAR` — SNAP-Based Pipeline (Easiest for Full Processing)

**GitHub**: [johntruckenbrodt/pyroSAR](https://github.com/johntruckenbrodt/pyroSAR)
**Install**: `pip install pyroSAR` (requires ESA SNAP installed separately)

Wraps SNAP's `Terrain-Correction` operator. The output is a geocoded GeoTIFF with standard CRS — every pixel in the output has a geographic coordinate via the affine transform.

```python
from pyroSAR.snap.util import geocode

geocode(
    infile="S1A_IW_SLC__*.SAFE",
    outdir="./output/",
    spacing=10,                     # output pixel spacing in meters
    t_srs=4326,                     # output CRS (WGS84)
    export_extra=["incidenceAngleFromEllipsoid", "localIncidenceAngle"],
    terrainFlattening=True,
    cleanup=True
)
# Output: GeoTIFF readable with rasterio, with affine transform
```

Read coordinates from the output with rasterio:

```python
import rasterio
import numpy as np

with rasterio.open("output/S1A_IW_SLC_*_Gamma0_VV.tif") as src:
    transform = src.transform
    height, width = src.height, src.width

    # Generate coordinate arrays for every pixel
    rows, cols = np.meshgrid(np.arange(height), np.arange(width), indexing='ij')
    lons, lats = rasterio.transform.xy(transform, rows, cols)
    lons = np.array(lons)
    lats = np.array(lats)
```

---

### Option D: GDAL SAFE Driver (No Extra Dependencies)

GDAL 2.1+ includes a native Sentinel-1 SAFE driver that reads GCPs from the annotation XML automatically. You can warp the image to a geographic projection using the GCPs:

```bash
# Step 1: inspect — GDAL reads GCPs from annotation XML automatically
gdalinfo "S1A_IW_SLC__*.SAFE"

# Step 2: warp to WGS84 using GCPs (approximate, flat-Earth)
gdal_translate -of GTiff "SENTINEL1_DS:/path/to.SAFE:IW2_VV" iw2_vv_gcps.tif
gdalwarp -tps -t_srs EPSG:4326 iw2_vv_gcps.tif iw2_vv_wgs84.tif
```

Or in Python:

```python
from osgeo import gdal

ds = gdal.Open("SENTINEL1_DS:/path/to/S1A_IW_SLC__*.SAFE:IW2_VV")
gcps = ds.GetGCPs()           # list of gdal.GCP objects, each has (GCPPixel, GCPLine, GCPX, GCPY)

# Warp using GCPs
gdal.Warp(
    "output_geocoded.tif",
    ds,
    dstSRS="EPSG:4326",
    tps=True                  # thin-plate spline interpolation of GCPs
)
```

---

### Option E: `isce-framework/s1-reader` — Low-Level Burst Access

**GitHub**: [isce-framework/s1-reader](https://github.com/isce-framework/s1-reader)
**Install**: `pip install s1-reader`

Provides a `Sentinel1BurstSlc` object for each burst with all metadata needed for full Range-Doppler geocoding, including orbit state vectors and the geolocation grid. Designed as the I/O layer for the ISCE3 processing framework.

```python
from s1reader import load_bursts

# Load bursts for a given sub-swath and polarization
bursts = load_bursts(
    path="S1A_IW_SLC__*.zip",   # or .SAFE
    orbit_path="precise_orbit.EOF",
    swath_num=2,                  # IW2
    pol="VV"
)

burst = bursts[4]                 # burst index
print(burst.sensing_start)        # azimuth time of first line
print(burst.radar_center_frequency)
print(burst.orbit)                # orbit state vectors

# Compute lat/lon for a pixel using the burst's geometry
lat, lon, height = burst.get_latlon(row=500, col=1000)
```

---

## Decision Guide: Which Approach to Use?

```
Are you doing ship detection over ocean (flat scene)?
├─ YES → Use GCP interpolation
│         Fast, accurate enough (~10-50m), no DEM needed
│         Best tools: xarray-sentinel, or manual XML parse + scipy
│
└─ NO (coastal, mountainous, InSAR, need <10m accuracy)?
          └─ Use full Range-Doppler geocoding
             Best tools: sarsen (pure Python), pyroSAR+SNAP (easiest)
             or ISCE2 (most rigorous)
```

For ship detection, the **GCP interpolation approach is sufficient**. Ships are large enough (tens of meters) that a ~50 m coordinate error is acceptable, and the ocean is flat so GCPs from the annotation XML are accurate.

---

## Summary of Packages

| Package | Method | DEM needed | Dask/Cloud | Install |
|---|---|---|---|---|
| `xarray-sentinel` | GCP interpolation | No | Yes | `pip install xarray-sentinel` |
| `sarsen` | Range-Doppler | Yes | Yes (Dask) | `pip install sarsen` |
| `pyroSAR` | Range-Doppler (via SNAP) | Auto-download | No | `pip install pyrosar` + SNAP |
| `s1-reader` | Both (ISCE3 ecosystem) | Optional | No | `pip install s1-reader` |
| GDAL SAFE driver | GCP warp (TPS) | No | No | System GDAL ≥ 2.1 |
| ISCE2 `rdr2geo` | Range-Doppler | Yes | No | conda (complex install) |

---

## References

[1] ESA. *Guide to Sentinel-1 Geocoding*. [https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf](https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf)

[2] ESA. *Summary of the Guide to Sentinel-1 Geocoding (2019)*. [https://earth.esa.int/eogateway/documents/20142/1365485/Geocoding-of-Sentinel-1.pdf](https://earth.esa.int/eogateway/documents/20142/1365485/Geocoding-of-Sentinel-1.pdf)

[3] xarray-sentinel GitHub. [https://github.com/bopen/xarray-sentinel](https://github.com/bopen/xarray-sentinel)

[4] sarsen GitHub. [https://github.com/bopen/sarsen](https://github.com/bopen/sarsen)

[5] pyroSAR GitHub. [https://github.com/johntruckenbrodt/pyroSAR](https://github.com/johntruckenbrodt/pyroSAR)

[6] s1-reader GitHub (ISCE framework). [https://github.com/isce-framework/s1-reader](https://github.com/isce-framework/s1-reader)

[7] GDAL SAFE Driver documentation. [https://gdal.org/drivers/raster/safe.html](https://gdal.org/drivers/raster/safe.html)

[8] NASA Earthdata. *Geocode Sentinel-1 with GDAL*. [https://www.earthdata.nasa.gov/learn/data-recipes/geocode-sentinel-1-gdal](https://www.earthdata.nasa.gov/learn/data-recipes/geocode-sentinel-1-gdal)

[9] ISCE2 GitHub. [https://github.com/isce-framework/isce2](https://github.com/isce-framework/isce2)
