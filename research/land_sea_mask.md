# Land/Sea Masking for SAR Ship Detection

## The Problem

Your SAR amplitude GeoTIFFs cover large swaths that include coastlines and land. Ships only occur at sea, so before running any detection you want to:
1. **Exclude land pixels** from detection (avoids false alarms on bright land targets)
2. **Restrict to the North Sea** (your region of interest)
3. **Flag pixels** as `land`, `sea`, or `unknown (coastal)` per pixel

There are three approaches, from simplest to most accurate:

| Approach | Resolution | Speed | Accuracy at coast |
|---|---|---|---|
| **global-land-mask** (GLOBE raster) | ~1 km | Very fast | Moderate |
| **Natural Earth / regionmask** (polygon) | ~10–50 m shoreline | Fast | Good |
| **OSM land polygons** (polygon) | ~1–10 m shoreline | Moderate | Excellent |

For ship detection, **OSM land polygons** are the gold standard — the coastline is accurate at SAR pixel scale (~10 m). For a quick first pass, `global-land-mask` is fine.

---

## Data Sources

### Source 1: Marine Regions — North Sea Polygon (MRGID 2350)

[marineregions.org](https://www.marineregions.org) is the authoritative source for named sea area boundaries. The **North Sea** is IHO Sea Area **MRGID 2350**. You can download it directly or query the REST API.

**Direct download page**: [https://marineregions.org/gazetteer.php?p=details&id=2350](https://marineregions.org/gazetteer.php?p=details&id=2350)

**WFS API** (returns GeoJSON/GML for any MRGID):
```
https://geo.vliz.be/geoserver/MarineRegions/ows?service=WFS&version=1.0.0
  &request=GetFeature&typeName=MarineRegions:iho&CQL_FILTER=mrgid=2350
  &outputFormat=application/json
```

**Download via Python**:
```python
import requests
import geopandas as gpd
from io import BytesIO

def download_north_sea_polygon(mrgid: int = 2350) -> gpd.GeoDataFrame:
    """Download North Sea boundary polygon from Marine Regions WFS."""
    wfs_url = (
        "https://geo.vliz.be/geoserver/MarineRegions/ows"
        "?service=WFS&version=1.0.0&request=GetFeature"
        "&typeName=MarineRegions:iho"
        f"&CQL_FILTER=mrgid={mrgid}"
        "&outputFormat=application/json"
    )
    response = requests.get(wfs_url, timeout=30)
    response.raise_for_status()
    gdf = gpd.read_file(BytesIO(response.content))
    gdf = gdf.set_crs("EPSG:4326")
    return gdf

north_sea = download_north_sea_polygon()
north_sea.to_file("data/north_sea.gpkg", driver="GPKG")
print(north_sea.geometry.iloc[0])  # Polygon boundary
```

**Also available as direct download** from [https://www.marineregions.org/downloads.php](https://www.marineregions.org/downloads.php) → "IHO Sea Areas" shapefile (covers all world seas, filter by name or MRGID).

---

### Source 2: OSM Land Polygons (Best Coastline Accuracy)

OpenStreetMap provides a pre-processed, globally consistent land polygon derived from coastline data. Updated weekly.

**Download**: [https://osmdata.openstreetmap.de/data/land-polygons.html](https://osmdata.openstreetmap.de/data/land-polygons.html)

Two options:
- `land-polygons-split-4326.zip` — split into manageable tiles, WGS84 (~700 MB)
- `simplified-land-polygons-complete-3857.zip` — simplified for large-scale use

For the North Sea region, you only need to load and clip to your area of interest — no need to hold the full global dataset in memory.

```python
import geopandas as gpd
from shapely.geometry import box

# Load only the North Sea bounding box extent from OSM land polygons
# Bounding box: North Sea approx (lon -5 to 10, lat 51 to 62)
north_sea_bbox = box(-5, 51, 10, 62)

land = gpd.read_file(
    "land-polygons-split-4326/land_polygons.shp",
    bbox=north_sea_bbox   # spatial filter: only loads intersecting tiles
)
land = land.clip(north_sea_bbox)
land.to_file("data/north_sea_land.gpkg", driver="GPKG")
print(f"Loaded {len(land)} land polygons covering the North Sea region")
```

---

### Source 3: Natural Earth (Simpler, Lower Resolution)

Natural Earth provides 1:10m, 1:50m, and 1:110m scale vector data. Good for visualisation and coarse masking.

```python
import geopandas as gpd

# Land polygons at 1:10m scale (most detailed Natural Earth)
land = gpd.read_file(
    "https://naturalearth.s3.amazonaws.com/"
    "10m_physical/ne_10m_land.zip"
)
```

Or via `cartopy` (auto-downloads and caches):
```python
import cartopy.io.shapereader as shpreader
import geopandas as gpd

land_shp = shpreader.natural_earth(resolution='10m', category='physical', name='land')
land = gpd.read_file(land_shp)
```

---

### Source 4: `global-land-mask` (Fastest Point Lookup)

A Python package based on the NOAA GLOBE elevation dataset (~1 km resolution). No shapefiles needed. Ideal for quick filtering of lat/lon arrays.

**Install**: `pip install global-land-mask`

```python
from global_land_mask import globe
import numpy as np

# Check a single point
is_land = globe.is_land(lat=52.5, lon=4.0)   # False → it's sea (North Sea)
is_land = globe.is_land(lat=52.3, lon=4.9)   # True → land (Netherlands)

# Check a grid of lat/lon values (vectorized, very fast)
lats = np.linspace(51, 62, 1000)
lons = np.linspace(-5, 10, 1000)
lat_grid, lon_grid = np.meshgrid(lats, lons)

land_mask = globe.is_land(lat_grid, lon_grid)  # Boolean array, True = land
sea_mask  = ~land_mask
```

**Performance**: ~6000× faster than Basemap for large arrays. Uses nearest-neighbor lookup on the 1 km pre-computed grid.

**Limitations**: 1 km resolution means coastal pixels (< 1 km from shore) are unreliable. Lakes are classified as land.

---

## Applying the Mask to Your GeoTIFF

Once you have a land polygon (from OSM or Marine Regions), you can apply it to your SAR GeoTIFF two ways:

### Option A: Rasterize the Land Polygon to Match Your Image

This is the most efficient approach for repeated masking of the same scene — compute the mask once and reuse it.

```python
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_bounds
import geopandas as gpd
from shapely.geometry import mapping

def make_land_mask(
    tiff_path: str,
    land_polygons_path: str,
    output_mask_path: str | None = None
) -> np.ndarray:
    """
    Rasterize land polygons to a boolean mask matching the GeoTIFF grid.

    Returns a boolean array: True = land, False = sea.
    """
    with rasterio.open(tiff_path) as src:
        transform = src.transform
        crs       = src.crs
        height    = src.height
        width     = src.width

    # Load and reproject land polygons to match the raster CRS
    land = gpd.read_file(land_polygons_path)
    land = land.to_crs(crs)

    # Convert to (geometry, burn_value) pairs for rasterize
    shapes = [(mapping(geom), 1) for geom in land.geometry if geom is not None]

    # Rasterize: pixels inside land polygons = 1, sea = 0
    land_mask = rasterize(
        shapes,
        out_shape=(height, width),
        transform=transform,
        fill=0,          # default = sea
        dtype=np.uint8,
        all_touched=False  # only pixels whose centroid is inside polygon
    ).astype(bool)       # True = land

    if output_mask_path:
        with rasterio.open(
            output_mask_path, 'w',
            driver='GTiff',
            height=height, width=width,
            count=1, dtype=np.uint8,
            crs=crs, transform=transform,
            compress='lzw'
        ) as dst:
            dst.write(land_mask.astype(np.uint8), 1)

    return land_mask


# Usage
land_mask = make_land_mask(
    tiff_path="S1A_IW_SLC_VV_20210501.tif",
    land_polygons_path="data/north_sea_land.gpkg",
    output_mask_path="S1A_IW_SLC_VV_20210501_landmask.tif"
)

# Apply to SAR amplitude
with rasterio.open("S1A_IW_SLC_VV_20210501.tif") as src:
    amplitude = src.read(1).astype(np.float32)

amplitude_sea = np.where(land_mask, np.nan, amplitude)  # land pixels → NaN
```

---

### Option B: Point-in-Polygon Check on lat/lon Grid

If you already have a lat/lon grid per pixel (from your geocoding step), use `shapely` to check which pixels fall inside the North Sea polygon and outside land polygons.

```python
import numpy as np
import geopandas as gpd
from shapely.geometry import MultiPoint
from shapely.vectorized import contains  # fast vectorized version

def classify_pixels(
    lat_grid: np.ndarray,
    lon_grid: np.ndarray,
    north_sea_polygon,    # shapely Polygon/MultiPolygon
    land_polygon,         # shapely Polygon/MultiPolygon
) -> np.ndarray:
    """
    Classify each pixel as:
      0 = outside North Sea
      1 = in North Sea, on sea
      2 = in North Sea, on land (coast)

    Returns integer array of shape (height, width).
    """
    from shapely.vectorized import contains as shp_contains

    flat_lons = lon_grid.ravel()
    flat_lats = lat_grid.ravel()

    in_north_sea = shp_contains(north_sea_polygon, flat_lons, flat_lats)
    on_land      = shp_contains(land_polygon, flat_lons, flat_lats)

    result = np.zeros(flat_lons.shape, dtype=np.uint8)
    result[in_north_sea & ~on_land] = 1   # sea
    result[in_north_sea & on_land]  = 2   # land within North Sea area

    return result.reshape(lat_grid.shape)
```

**Note**: `shapely.vectorized.contains` is much faster than calling `.contains()` in a Python loop, but still slower than rasterization for large images. For a 15000×25000 image (375M pixels), prefer Option A.

---

### Option C: `global-land-mask` on the lat/lon Grid (Fastest, Coarsest)

```python
from global_land_mask import globe
import numpy as np

# lat_grid, lon_grid: shape (height, width) from your geocoding
land_mask = globe.is_land(lat_grid, lon_grid)   # True = land
sea_mask  = ~land_mask

# Apply to amplitude
with rasterio.open("amplitude.tif") as src:
    amplitude = src.read(1).astype(np.float32)

amplitude_sea = np.where(land_mask, np.nan, amplitude)
```

---

## Complete Workflow: North Sea Sea-Only Mask

Combining North Sea boundary + OSM land removal:

```python
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.features import rasterize
from shapely.geometry import mapping, box
import requests
from io import BytesIO


def build_north_sea_sea_mask(tiff_path: str) -> np.ndarray:
    """
    Build a sea-only mask for the North Sea:
      True  = pixel is in the North Sea AND is not land
      False = pixel is on land or outside the North Sea
    """
    with rasterio.open(tiff_path) as src:
        transform = src.transform
        crs       = src.crs
        height    = src.height
        width     = src.width

    # --- Step 1: Download North Sea polygon from Marine Regions ---
    wfs_url = (
        "https://geo.vliz.be/geoserver/MarineRegions/ows"
        "?service=WFS&version=1.0.0&request=GetFeature"
        "&typeName=MarineRegions:iho&CQL_FILTER=mrgid=2350"
        "&outputFormat=application/json"
    )
    north_sea_gdf = gpd.read_file(BytesIO(requests.get(wfs_url).content))
    north_sea_gdf = north_sea_gdf.set_crs("EPSG:4326").to_crs(crs)

    # --- Step 2: Load OSM land polygons clipped to North Sea extent ---
    land_gdf = gpd.read_file(
        "land-polygons-split-4326/land_polygons.shp",
        bbox=north_sea_gdf.total_bounds
    ).to_crs(crs)

    # --- Step 3: Rasterize North Sea polygon (1 = inside North Sea) ---
    north_sea_mask = rasterize(
        [(mapping(geom), 1) for geom in north_sea_gdf.geometry],
        out_shape=(height, width), transform=transform,
        fill=0, dtype=np.uint8, all_touched=False
    ).astype(bool)

    # --- Step 4: Rasterize land polygons (1 = land) ---
    land_mask = rasterize(
        [(mapping(geom), 1) for geom in land_gdf.geometry],
        out_shape=(height, width), transform=transform,
        fill=0, dtype=np.uint8, all_touched=False
    ).astype(bool)

    # --- Step 5: Sea = inside North Sea AND not land ---
    sea_mask = north_sea_mask & ~land_mask

    return sea_mask   # True = safe to look for ships here


# Usage
sea_mask = build_north_sea_sea_mask("S1A_IW_SLC_VV_20210501.tif")

with rasterio.open("S1A_IW_SLC_VV_20210501.tif") as src:
    amplitude = src.read(1).astype(np.float32)

# Zero out land for inference
amplitude_sea_only = amplitude * sea_mask.astype(np.float32)
```

---

## Integration with Ship Detection Pipeline

When chipping your GeoTIFF into 640×640 tiles for YOLO:

```python
def chip_sea_tiles(
    tiff_path: str,
    sea_mask: np.ndarray,
    chip_size: int = 640,
    stride: int = 512,
    min_sea_fraction: float = 0.5
):
    """
    Yield image chips that are at least `min_sea_fraction` sea pixels.
    Skips chips that are mostly land — no ships there.
    """
    with rasterio.open(tiff_path) as src:
        amplitude = src.read(1).astype(np.float32)

    height, width = amplitude.shape

    for row in range(0, height - chip_size, stride):
        for col in range(0, width - chip_size, stride):
            sea_chip = sea_mask[row:row+chip_size, col:col+chip_size]
            sea_fraction = sea_chip.mean()

            if sea_fraction < min_sea_fraction:
                continue  # skip mostly-land chips

            amp_chip = amplitude[row:row+chip_size, col:col+chip_size]
            yield amp_chip, sea_chip, (row, col)
```

---

## Summary: Which Source to Use

| Use case | Recommended source | Why |
|---|---|---|
| Quick prototype / coarse masking | `global-land-mask` | Zero setup, instant, 1 km res sufficient far from coast |
| North Sea boundary (ROI) | **Marine Regions MRGID 2350** | Authoritative IHO boundary, easy WFS API download |
| Accurate coast masking (< 100 m) | **OSM land polygons** | ~1–10 m accuracy, updated weekly |
| General-purpose land polygon | **Natural Earth 1:10m** | Easy to load, good for visualisation |
| Full pipeline | Marine Regions + OSM | North Sea boundary as outer mask, OSM for coast accuracy |

---

## References

[1] Marine Regions — North Sea (MRGID 2350). [https://marineregions.org/gazetteer.php?p=details&id=2350](https://marineregions.org/gazetteer.php?p=details&id=2350)

[2] Marine Regions Downloads (IHO Sea Areas shapefile). [https://www.marineregions.org/downloads.php](https://www.marineregions.org/downloads.php)

[3] OSM Land Polygons. [https://osmdata.openstreetmap.de/data/land-polygons.html](https://osmdata.openstreetmap.de/data/land-polygons.html)

[4] OSM Water Polygons. [https://osmdata.openstreetmap.de/data/water-polygons.html](https://osmdata.openstreetmap.de/data/water-polygons.html)

[5] Natural Earth 1:10m Ocean Vectors. [https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-ocean/](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-ocean/)

[6] global-land-mask GitHub. [https://github.com/toddkarin/global-land-mask](https://github.com/toddkarin/global-land-mask)

[7] Rasterio — Masking a raster using a shapefile. [https://rasterio.readthedocs.io/en/latest/topics/masking-by-shapefile.html](https://rasterio.readthedocs.io/en/latest/topics/masking-by-shapefile.html)

[8] regionmask — Landmask (NaturalEarth). [https://regionmask.readthedocs.io/en/stable/defined_landmask.html](https://regionmask.readthedocs.io/en/stable/defined_landmask.html)
