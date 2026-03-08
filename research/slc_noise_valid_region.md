# SLC Image Noise and Valid Region Extraction

## Why SLC Images Have So Much Noise

Sentinel-1 IW SLC images look very noisy, especially at the edges. This isn't random — there are several distinct, well-understood noise sources, each requiring a different fix.

---

## 1. Types of Noise in IW SLC Images

### 1.1 Burst Boundary Black Fill

The most visually obvious "noise". In TOPS mode, each sub-swath is acquired as **9 bursts** with a small time gap between them. ESA fills the gap pixels with zeros. These show up as dark horizontal stripes across the full image width.

```
| burst 0 | [black] | burst 1 | [black] | burst 2 | ... |
```

These are **not noise** — they are intentionally empty. The fix is **debursting** (SNAP's `TOPSAR-Deburst`), which stitches the bursts together and removes the black gaps.

### 1.2 Burst Edge Invalid Pixels (firstValidSample / lastValidSample)

Within each burst, not every pixel is valid. The first few and last few **columns** of each burst line contain invalid data because the sensor is transitioning between beam positions. These are recorded in the annotation XML per burst per line:

```xml
<firstValidSample>55</firstValidSample>
<lastValidSample>24519</lastValidSample>
```

Everything outside `[firstValidSample, lastValidSample]` is **invalid** — it typically appears as near-zero amplitude but can also be bright noise artefacts.

### 1.3 Sub-Swath Boundary Noise (Intensity Steps)

IW mode has three sub-swaths (IW1, IW2, IW3). At the boundaries between sub-swaths, there is an **intensity discontinuity** — the thermal noise floor differs between swaths, and the gain correction at the edges is imperfect. After merging the sub-swaths (SNAP's `TOPSAR-Merge`), you will see a visible seam.

### 1.4 Thermal Noise (Additive Noise Floor)

SAR receivers have electronic thermal noise that adds a constant noise floor to every pixel. In **VH (cross-polarization)** this is especially severe — the thermal noise can be comparable to or larger than the ocean backscatter signal. In VV over ocean, it is less dominant but still important near the far range (high incidence angles).

ESA provides **noise LUTs** (Look-Up Tables) in the annotation XML that model the expected thermal noise power per pixel. These can be subtracted.

The problem is **particularly severe** in IW SLC's **cross-polarization (VH)**:
- Near-range pixels (low incidence angle) have low ocean backscatter → SNR is poor
- Far-range pixels have better SNR but still noisy at the swath edges

### 1.5 Scalloping Noise

In TOPS mode, the antenna sweeps azimuthally across each burst. Targets at the edge of the burst are illuminated under a different part of the antenna beam pattern than targets at the burst centre. If not corrected, this causes **intensity modulation in azimuth** — the image "scallops" (varies systematically in brightness along the flight direction).

ESA applies a scalloping correction during processing, but residual scalloping can remain, especially in EW (Extra Wide) mode and in VH polarization.

### 1.6 Range-Dependent Noise (NESZ)

The **Noise Equivalent Sigma Zero (NESZ)** varies across range (columns). Near the nadir side (near range), NESZ is higher — the noise floor is brighter. This means low-backscatter targets (calm sea surface) near the near-range edge can be noise-dominated.

### 1.7 Radio Frequency Interference (RFI)

External sources (ground-based radars, communications) can inject bright streaks or patterns into SAR images. These appear as horizontal or diagonal bright lines, particularly in certain geographic areas (Eastern Europe, Middle East, parts of Asia). Over the North Sea this is generally not a major issue.

---

## 2. The Valid Region Problem — Visually

A full IW SLC sub-swath looks like this in amplitude:

```
Column:    0    500   1000   ...   24500   25000
           |     |     |            |       |
Row 0:  [INVAL][INVAL][VALID ...... VALID][INVAL]   ← firstValidSample = 55
Row 1:  [INVAL][VALID ...................VALID][INV]
...
Row N:  [INVAL][INVAL][VALID .....VALID][INVAL]     ← irregular left/right edge
         ^^                                ^^
         Range-direction invalid margin
```

The valid window is different per row, and also varies between bursts. The boundary has an **irregular sawtooth shape** because of the TOPS beam steering geometry.

---

## 3. How to Extract the Valid Region

### Approach 1: Use the Annotation XML (Most Accurate)

The annotation XML contains, for every burst and every line, the exact valid pixel range:

```xml
<burst>
  <firstValidLine>0</firstValidLine>
  <lastValidLine>1502</lastValidLine>
  <firstValidSample>55 55 55 56 57 ... 55 54</firstValidSample>  <!-- one per line -->
  <lastValidSample>24519 24519 24518 ... 24520</lastValidSample>
</burst>
```

Parse this to build a **per-pixel boolean mask**:

```python
import xml.etree.ElementTree as ET
import numpy as np

def build_valid_pixel_mask(annotation_xml: str, burst_index: int) -> np.ndarray:
    """
    Build a boolean valid-pixel mask for one burst from the annotation XML.
    True = valid data, False = border/invalid.
    """
    tree = ET.parse(annotation_xml)
    root = tree.getroot()

    bursts = root.findall('.//burst')
    burst  = bursts[burst_index]

    n_lines  = int(root.find('.//linesPerBurst').text)
    n_pixels = int(root.find('.//samplesPerBurst').text)

    first_valid_line = int(burst.find('firstValidLine').text)
    last_valid_line  = int(burst.find('lastValidLine').text)

    # firstValidSample / lastValidSample: space-separated int per line
    fvs = list(map(int, burst.find('firstValidSample').text.split()))
    lvs = list(map(int, burst.find('lastValidSample').text.split()))

    mask = np.zeros((n_lines, n_pixels), dtype=bool)

    for line_idx in range(first_valid_line, last_valid_line + 1):
        fv = fvs[line_idx]
        lv = lvs[line_idx]
        mask[line_idx, fv:lv + 1] = True

    return mask  # True = valid


# Build mask for burst 4 of IW2 VV
mask = build_valid_pixel_mask("annotation/s1a-iw2-slc-vv-*.xml", burst_index=4)

# Apply to SLC amplitude
import rasterio
with rasterio.open("measurement/s1a-iw2-slc-vv-*.tiff") as src:
    amplitude = np.abs(src.read(1))  # complex → amplitude

amplitude_valid = np.where(mask, amplitude, np.nan)
```

### Approach 2: `xarray-sentinel` (Cleanest Python API)

`xarray-sentinel` exposes valid pixel information natively per burst:

```python
import xarray as xr
import numpy as np

# Open a specific burst
burst_ds = xr.open_dataset(
    "S1A_IW_SLC__*.SAFE",
    engine="sentinel-1",
    group="IW2/VV/burst_4"
)

# The dataset has azimuth_time × slant_range_time dimensions
# 'valid' coordinate or dimension shows valid pixel extent

# Access amplitude
slc_complex = burst_ds["measurement"]          # complex64 array
amplitude   = np.abs(slc_complex.values)

# xarray-sentinel exposes valid sample indices via the annotation
# Check burst metadata for firstValidSample / lastValidSample
print(burst_ds)
```

### Approach 3: Amplitude Thresholding (Quick and Dirty)

Invalid pixels are typically **exactly zero** (black fill) or extremely close to zero (noise floor). A simple threshold separates them from valid ocean pixels:

```python
import numpy as np

def amplitude_valid_mask(amplitude: np.ndarray, threshold: float = 1e-6) -> np.ndarray:
    """
    Simple valid mask: pixels above threshold are considered valid.
    Works well for open-ocean scenes where valid pixels always have some backscatter.
    NOT reliable near land (land pixels can be bright even at edges).
    """
    return amplitude > threshold

# More robust: look for the connected valid region
from scipy.ndimage import binary_fill_holes, binary_erosion

def connected_valid_mask(amplitude: np.ndarray, threshold: float = 1e-6) -> np.ndarray:
    """
    Find the main connected valid data region, fill holes, erode borders slightly.
    Handles the irregular sawtooth valid boundary.
    """
    raw_mask = amplitude > threshold

    # Fill interior holes (e.g. ships, dark ocean patches)
    filled = binary_fill_holes(raw_mask)

    # Erode slightly to remove thin noisy border strip (optional)
    # eroded = binary_erosion(filled, iterations=5)

    return filled
```

### Approach 4: SNAP's Operators (Full Pipeline)

SNAP has dedicated operators for all these corrections. Run via GPT (command line) or pyroSAR:

```bash
# Full SLC preprocessing with valid-region awareness
# Graph: Read → TOPSAR-Split → Apply-Orbit → Calibrate → Deburst → Subset → Write

gpt graph.xml \
  -Pinput="S1A_IW_SLC__*.SAFE" \
  -Psubswath=IW2 \
  -PfirstBurstIndex=4 \
  -PlastBurstIndex=6 \
  -Ppolarizations=VV \
  -Poutput="IW2_VV_debursted.tif"
```

---

## 4. How to Crop to Only Your Region of Interest

Once you know which sub-swath and burst range covers the North Sea area you care about, you can select only those — dramatically reducing data volume.

### Step 1: Identify Which Bursts Cover Your Area

```python
import xarray as xr
import numpy as np
from shapely.geometry import box

def find_relevant_bursts(
    safe_path: str,
    subswath: str,           # "IW1", "IW2", or "IW3"
    polarization: str,       # "VV" or "VH"
    roi_bbox: tuple,         # (min_lon, min_lat, max_lon, max_lat)
) -> list[int]:
    """Return the burst indices that intersect the ROI bounding box."""
    roi = box(*roi_bbox)
    relevant = []

    for burst_idx in range(9):  # IW mode always has 9 bursts per sub-swath
        try:
            gcp = xr.open_dataset(
                safe_path,
                engine="sentinel-1",
                group=f"{subswath}/{polarization}/burst_{burst_idx}/gcp"
            )
            # Burst bounding box from GCPs
            min_lon = float(gcp.longitude.min())
            max_lon = float(gcp.longitude.max())
            min_lat = float(gcp.latitude.min())
            max_lat = float(gcp.latitude.max())
            burst_box = box(min_lon, min_lat, max_lon, max_lat)

            if roi.intersects(burst_box):
                relevant.append(burst_idx)
        except Exception:
            continue

    return relevant


# North Sea ROI
north_sea_roi = (-5.0, 51.0, 10.0, 62.0)
burst_indices = find_relevant_bursts(
    "S1A_IW_SLC__*.SAFE", "IW2", "VV", north_sea_roi
)
print(f"Relevant bursts: {burst_indices}")  # e.g. [2, 3, 4, 5]
```

### Step 2: Load Only Relevant Bursts and Apply Valid Mask

```python
def load_valid_ocean_amplitude(
    safe_path: str,
    subswath: str,
    polarization: str,
    burst_indices: list[int],
    annotation_xml: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Load amplitude for selected bursts, applying the per-pixel valid mask.
    Returns: amplitude (masked), lat_grid, lon_grid
    """
    amplitudes, lats, lons, masks = [], [], [], []

    for idx in burst_indices:
        burst_ds = xr.open_dataset(
            safe_path, engine="sentinel-1",
            group=f"{subswath}/{polarization}/burst_{idx}"
        )
        gcp_ds = xr.open_dataset(
            safe_path, engine="sentinel-1",
            group=f"{subswath}/{polarization}/burst_{idx}/gcp"
        )

        # Complex SLC → amplitude
        amp = np.abs(burst_ds["measurement"].values)

        # Valid pixel mask from annotation XML
        valid_mask = build_valid_pixel_mask(annotation_xml, burst_index=idx)

        # Interpolate coordinates onto full pixel grid
        from scipy.interpolate import RectBivariateSpline
        gcp_rows = gcp_ds.azimuth_time.values.astype(float)
        gcp_cols = gcp_ds.slant_range_time.values.astype(float)

        lat_interp = RectBivariateSpline(
            np.arange(len(gcp_rows)), np.arange(len(gcp_cols)),
            gcp_ds["latitude"].values, kx=3, ky=3
        )
        lon_interp = RectBivariateSpline(
            np.arange(len(gcp_rows)), np.arange(len(gcp_cols)),
            gcp_ds["longitude"].values, kx=3, ky=3
        )

        lat_full = lat_interp(np.arange(amp.shape[0]), np.arange(amp.shape[1]))
        lon_full = lon_interp(np.arange(amp.shape[0]), np.arange(amp.shape[1]))

        # Apply valid mask: set invalid pixels to NaN
        amp_valid = np.where(valid_mask, amp, np.nan)

        amplitudes.append(amp_valid)
        lats.append(lat_full)
        lons.append(lon_full)

    # Stack all bursts vertically (azimuth direction)
    return (
        np.vstack(amplitudes),
        np.vstack(lats),
        np.vstack(lons),
    )
```

---

## 5. Thermal Noise Removal

### Using `sentinel1denoised` (Nansen Center)

The best open-source Python tool for this. Handles thermal noise subtraction, scalloping correction, and angular correction. Particularly important for **VH** polarization over ocean.

**GitHub**: [nansencenter/sentinel1denoised](https://github.com/nansencenter/sentinel1denoised)
**Install**: `pip install git+https://github.com/nansencenter/sentinel1denoised`

```python
from sentinel1denoised import Sentinel1Image

# Open a Sentinel-1 product (zip or SAFE folder)
s1 = Sentinel1Image("S1A_IW_SLC__1SDV_20240615.zip")

# Remove thermal noise using ESA's official LUT
sigma0_vv = s1.remove_thermal_noise("VV", algorithm="ESA")
sigma0_vh = s1.remove_thermal_noise("VH", algorithm="ESA")

# Or use Nansen Center's improved algorithm (better for VH)
sigma0_vh_nersc = s1.remove_thermal_noise("VH", algorithm="NERSC")

# Scalloping correction (important for EW mode, less so for IW)
s1.correct_scalloping("VV")
```

### Manual Thermal Noise Subtraction from LUT

If you prefer to do it yourself without the library:

```python
import xml.etree.ElementTree as ET
import numpy as np
from scipy.interpolate import RectBivariateSpline

def load_noise_lut(annotation_xml: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Load the thermal noise LUT from the calibration annotation XML.
    Returns: (line_indices, pixel_indices, noise_lut_values)
    """
    tree = ET.parse(annotation_xml)   # use the calibration XML, not annotation
    root = tree.getroot()

    noise_ranges = root.findall('.//noiseRangeVector')

    lines, pixels_list, lut_values = [], [], []

    for nr in noise_ranges:
        line = int(nr.find('line').text)
        pixels = list(map(int, nr.find('pixel').text.split()))
        lut    = list(map(float, nr.find('noiseLut').text.split()))
        lines.append(line)
        pixels_list.append(pixels)
        lut_values.append(lut)

    return lines, pixels_list, lut_values


def subtract_thermal_noise(
    intensity: np.ndarray,   # sigma0 intensity (calibrated)
    noise_lut: np.ndarray,   # interpolated noise power, same shape
) -> np.ndarray:
    """Subtract thermal noise floor from calibrated intensity."""
    denoised = intensity - noise_lut
    denoised = np.clip(denoised, 0, None)  # no negative power
    return denoised
```

### Using SNAP's Thermal Noise Removal (via pyroSAR)

```python
from pyroSAR.snap.util import geocode

# pyroSAR's geocode() applies ThermalNoiseRemoval by default
geocode(
    infile="S1A_IW_SLC__*.SAFE",
    outdir="./output/",
    spacing=10,
    terrainFlattening=True,
    # Thermal noise removal is included in the default graph
)
```

---

## 6. Border Noise Removal for GRD Products

If you are working from **GRD** (not SLC), ESA's GRD products prior to March 2018 had a specific border noise problem. SNAP has a dedicated operator:

```bash
# SNAP GPT — Border Noise Removal for GRD
gpt Remove-GRD-Border-Noise \
  -PborderLimit=500 \
  -PtrimThreshold=0.5 \
  -Ssource="input_GRD.dim" \
  -t "output_no_border_noise.dim"
```

The algorithm scans from the image border inward, detecting the noise/data boundary by the ratio between adjacent pixels. Everything outside the boundary is zeroed out [1].

For Python, the equivalent using the SNAP Python API:

```python
import snappy
from snappy import ProductIO, GPF, HashMap

def remove_grd_border_noise(product):
    params = HashMap()
    params.put('borderLimit', 500)
    params.put('trimThreshold', 0.5)
    return GPF.createProduct('Remove-GRD-Border-Noise', params, product)
```

---

## 7. Recommended Full Pipeline for Ship Detection

Combining all the above into a clean pipeline:

```
Raw IW SLC (.SAFE)
    │
    ├─ Step 1: TOPSAR-Split
    │          Select only IW2 (or whichever sub-swath covers your area)
    │          Select only the burst range that covers your ROI
    │          → reduces data volume by ~70%
    │
    ├─ Step 2: Apply Orbit File
    │          Download precise orbit (POD), accurate to ~5 cm
    │
    ├─ Step 3: Calibration → sigma0 or beta0
    │          Convert raw DN to physical backscatter
    │
    ├─ Step 4: TOPSAR-Deburst
    │          Stitch bursts, remove black-fill gaps
    │
    ├─ Step 5: Thermal Noise Removal
    │          Use sentinel1denoised or SNAP's ThermalNoiseRemoval
    │          Critical for VH; beneficial for VV too
    │
    ├─ Step 6: Apply Valid Pixel Mask
    │          Zero or NaN pixels outside firstValidSample/lastValidSample
    │          This removes the irregular sawtooth border
    │
    ├─ Step 7: Apply Land/Sea Mask (see land_sea_mask.md)
    │          Restrict to North Sea water pixels only
    │
    ├─ Step 8: Terrain Correction (Range-Doppler)
    │          Geocode to lat/lon GeoTIFF
    │
    └─ Step 9: Convert to dB (optional)
               10 * log10(sigma0)
               Better visual range and more Gaussian-like noise
               → Ready for chip extraction and ML training
```

---

## 8. Visual Summary of Noise Sources and Fixes

| Noise Type | Location | Visible as | Fix |
|---|---|---|---|
| Burst black fill | Horizontal stripes across swath | Black bands | TOPSAR-Deburst |
| Burst edge invalid pixels | Left/right sawtooth border | Zero/garbage pixels | Valid mask from XML |
| Sub-swath boundary | Vertical seam at IW1/IW2/IW3 join | Intensity step | Thermal noise removal + TOPSAR-Merge |
| Thermal noise | Everywhere, worse at near-range and in VH | Grainy background, VH unusable without removal | sentinel1denoised or SNAP ThermalNoiseRemoval |
| Scalloping | Azimuth-direction intensity ripple | Striping in flight direction | Scalloping correction (sentinel1denoised) |
| GRD border noise | Scene edges (pre-2018 products) | Low-value noisy strips | SNAP Remove-GRD-Border-Noise |
| RFI | Diagonal/horizontal bright lines | Bright streaks | RFI detection/flagging |

---

## 9. Python Tools Summary

| Tool | Purpose | Install |
|---|---|---|
| `xarray-sentinel` | Read bursts + access valid pixel metadata | `pip install xarray-sentinel` |
| `sentinel1denoised` | Thermal noise + scalloping correction | `pip install git+https://github.com/nansencenter/sentinel1denoised` |
| `pyroSAR` | Full SNAP pipeline via Python | `pip install pyrosar` + SNAP |
| `scipy.ndimage` | Connected component masking, morphological ops | `pip install scipy` |
| `rasterio` | Read/write geocoded GeoTIFFs, apply vector masks | `pip install rasterio` |

---

## References

[1] Veci, L. et al. *An Operational Tool for the Automatic Detection and Removal of Border Noise in Sentinel-1 GRD Products*. MDPI Sensors, 18(10), 3454, 2018. [https://www.mdpi.com/1424-8220/18/10/3454](https://www.mdpi.com/1424-8220/18/10/3454)

[2] ESA. *SNAP S-1 GRD Border Noise Removal Operator*. [https://step.esa.int/main/wp-content/help/versions/11.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.calibration.ui/operators/RemoveGRDBorderNoise.html](https://step.esa.int/main/wp-content/help/versions/11.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.calibration.ui/operators/RemoveGRDBorderNoise.html)

[3] Nansen Center. *sentinel1denoised: Thermal noise subtraction, scalloping correction, angular correction*. [https://github.com/nansencenter/sentinel1denoised](https://github.com/nansencenter/sentinel1denoised)

[4] ESA SentiWiki. *S1 Processing — TOPSAR*. [https://sentiwiki.copernicus.eu/web/s1-processing](https://sentiwiki.copernicus.eu/web/s1-processing)

[5] ESA. *Sentinel-1 IW SLC Technical Guide — Single Look Complex*. [https://sentinel.esa.int/web/sentinel/technical-guides/sentinel-1-sar/products-algorithms/level-1-algorithms/single-look-complex](https://sentinel.esa.int/web/sentinel/technical-guides/sentinel-1-sar/products-algorithms/level-1-algorithms/single-look-complex)

[6] ESA. *Sentinel-1 SLC Bursts Documentation*. [https://documentation.dataspace.copernicus.eu/APIs/Sentinel-1%20SLC%20Burst.html](https://documentation.dataspace.copernicus.eu/APIs/Sentinel-1%20SLC%20Burst.html)

[7] MDPI. *Sentinel-1 GRD Preprocessing Workflow*. [https://www.mdpi.com/2504-3900/18/1/11](https://www.mdpi.com/2504-3900/18/1/11)
