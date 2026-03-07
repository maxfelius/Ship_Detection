# Orthorectification in SAR: What It Is and How It Works for Sentinel-1 SLC Data

## What Is Orthorectification?

An **orthorectified image** (or orthoimage) is one where every pixel has been repositioned so that it corresponds to its true geographic location on the Earth's surface — as if the image were viewed directly from above (planimetrically), with constant scale across the entire scene. Without this correction, ground features appear displaced from their true positions due to the sensor's viewing geometry and the Earth's topography.

For optical sensors, the problem is relatively simple: perspective distortion from a tilted or oblique camera angle. For SAR, the problem is fundamentally different and more complex, because **radar measures distance (range), not angle**, leading to a unique set of geometric distortions that must be corrected.

---

## Why SAR Imagery Requires Orthorectification

### The Slant-Range Geometry Problem

A SAR sensor illuminates the Earth side-looking, measuring the two-way travel time of radar pulses to construct an image. The resulting image is in **slant-range geometry**: the horizontal axis represents the slant distance from the sensor to the target, not the actual ground distance. This causes scale distortions — features near the sensor (near range) appear compressed relative to features further away (far range) [1].

### Terrain-Induced Distortions

When terrain relief is present, three systematic distortions arise:

**1. Foreshortening**
When a slope faces the radar, the radar beam reaches the base before the top. The entire slope gets compressed into fewer pixels than it would occupy on flat ground. At maximum foreshortening, a slope perpendicular to the radar beam is collapsed to a single pixel — it appears as a bright, narrow band [2].

**2. Layover**
At steep slopes (or small incidence angles), the radar beam reaches the *top* of a feature before its *base*. The return from the top arrives first, so the top is mapped to an earlier range position than the base — it is displaced toward the sensor and "lays over" the bottom. The feature appears inverted and displaced in the image [2].

**3. Shadow**
Slopes facing away from the sensor may be entirely outside the radar's line of sight. These regions receive no radar illumination and appear as black areas with no information. Larger incidence angles increase shadowing; smaller incidence angles increase layover [2].

These distortions mean that **without terrain correction, distances measured in the image do not correspond to real geographic distances**, and overlaying SAR data with maps or other imagery is incorrect.

---

## The Range-Doppler Geocoding Algorithm

The standard algorithm for SAR orthorectification is **Range-Doppler (RD) geocoding**, also called Range-Doppler terrain correction. It is the method implemented in ESA's SNAP toolbox (the primary tool for Sentinel-1 processing) [3].

The algorithm uses three key inputs:
- **Orbit state vectors** (satellite position and velocity at every moment during acquisition, from the image metadata or externally provided precise orbit files)
- **Radar timing annotations** (when each pulse was transmitted and received)
- **Digital Elevation Model (DEM)** (a 3D terrain model providing the elevation of each ground point)

### How It Works: Backward Geocoding

The RD algorithm works by **backward geocoding** — iterating over the output geographic grid (latitude/longitude) and finding the corresponding pixel in the radar image:

1. **For each output pixel**, take its geographic coordinates (lat, lon) and look up the terrain elevation from the DEM.
2. **Compute the range and azimuth** in radar geometry: using the orbit state vectors, calculate the slant-range distance and the Doppler frequency that corresponds to this 3D ground point.
3. **Identify the radar pixel** in the input image that corresponds to that range and azimuth.
4. **Interpolate the backscatter value** from the input radar image at that pixel location.
5. **Assign the value** to the output geographic pixel.

The Range-Doppler model consists of three equations:
- **Range equation**: the slant distance from the sensor to the ground point, derived from pulse travel time.
- **Doppler equation**: the along-track position, derived from the relative velocity between the sensor and the ground point.
- **Ellipsoid/DEM equation**: the 3D position of the ground point on the terrain surface [4].

Solving these three equations simultaneously for each output pixel produces a geometrically accurate, map-projected image.

---

## Orthorectification of Sentinel-1 SLC Data

### What Is Sentinel-1 SLC?

Sentinel-1 **SLC (Single Look Complex)** is the Level-1 product in which each pixel is represented as a **complex number** (in-phase I and quadrature Q components), preserving both **amplitude and phase** information. The data is in **slant-range geometry** — the raw radar imaging plane — and has not been detected or projected to the ground. This makes SLC data the richest SAR product but also the most geometrically raw [5].

In IW (Interferometric Wide) mode — the standard mode over oceans — SLC data is acquired using the **TOPS (Terrain Observation by Progressive Scans)** technique, where the antenna beam is electronically steered in the azimuth direction, dividing the swath into **3 sub-swaths** (IW1, IW2, IW3), each composed of **9 bursts** [6].

This TOPS structure creates additional complexity: each burst has its own timing, geometry, and Doppler characteristics, and burst boundaries must be handled carefully.

### Full Processing Pipeline: SLC → Orthorectified Product

To go from raw SLC to a terrain-corrected, geocoded image suitable for analysis (e.g., ship detection), the following steps are required [7][8]:

```
SLC (slant range, complex, TOPS burst structure)
    │
    ▼
1. TOPS Split (select sub-swath and polarization)
    │
    ▼
2. Apply Orbit File (load precise orbit state vectors)
    │
    ▼
3. Calibration (convert DN to sigma0 / beta0 / gamma0)
    │
    ▼
4. TOPS Deburst (remove burst boundaries, stitch bursts into continuous image)
    │
    ▼
5. [Optional] Multilooking (average looks to reduce speckle, square pixels)
    │
    ▼
6. [Optional] Speckle Filtering
    │
    ▼
7. Range-Doppler Terrain Correction (geocoding + orthorectification using DEM)
    │
    ▼
Orthorectified GRD-equivalent (map projection, corrected geometry)
```

#### Step-by-step Notes

**TOPS Deburst** is critical and specific to IW SLC data. Because the TOPS mode steers the antenna continuously across bursts, each burst has slightly different Doppler phase ramps and timing. Debursting stitches adjacent bursts seamlessly into a continuous image per sub-swath, removing the boundary artifacts [7].

**Multilooking** averages multiple independent looks in range and azimuth to trade resolution for reduced speckle and to produce approximately square pixels. It also converts the image from complex SLC to a real-valued detected (intensity) image.

**Orbit File Application** is essential for accurate orthorectification. Sentinel-1 provides:
- **Restituted orbit files**: available ~3 hours after acquisition, accuracy ~10 cm.
- **Precise orbit files (POD)**: available ~20 days after acquisition, accuracy ~5 cm [6].

Using precise orbits significantly improves the geolocation accuracy of the terrain correction step.

**Range-Doppler Terrain Correction** (SNAP operator: `Terrain-Correction`) performs the actual orthorectification using the RD geocoding algorithm described above. The DEM (commonly SRTM 1Sec or Copernicus DEM 30m) is resampled using bilinear interpolation to match the output grid. The output product is in a standard map projection (e.g., WGS84 / UTM) with each pixel at its true geographic position [3].

### Radiometric Terrain Correction (RTC)

Beyond geometric correction, terrain also affects **backscatter intensity**. Slopes facing the radar appear brighter (more energy intercepted per unit area) than slopes facing away, independent of the surface material. **Radiometric Terrain Correction (RTC)** normalizes backscatter values to account for local incidence angle variations caused by terrain. When combined with geometric terrain correction, the result is a **sigma0** or **gamma0** product that is both geometrically and radiometrically corrected [9].

### DEM Choice for Sentinel-1

| DEM | Resolution | Notes |
|---|---|---|
| SRTM 3Sec (~90m) | ~90 m | Default in SNAP, global coverage |
| SRTM 1Sec (~30m) | ~30 m | Higher detail, same source |
| Copernicus DEM GLO-30 | 30 m | Recommended for best accuracy |
| ASTER GDEM | 30 m | Alternative global DEM |

For flat maritime scenes (e.g., ship detection over open ocean), DEM choice has minimal impact since terrain is flat. However, for coastal areas near mountains or cliffs, DEM quality matters significantly.

---

## SLC vs. GRD: Why Orthorectify from SLC?

Sentinel-1 also distributes **GRD (Ground Range Detected)** products, which are already multilooked and projected to ground range. So why orthorectify from SLC?

| Aspect | GRD | SLC |
|---|---|---|
| Phase information | Lost | Preserved |
| Geometry | Ground range (flat Earth approx.) | Slant range (raw radar geometry) |
| Terrain correction applied | No (only flat-Earth projection) | No (raw) |
| Speckle | Reduced (multilook applied) | Full single-look speckle |
| Best starting point for... | Quick analysis | InSAR, full polarimetry, highest accuracy geocoding |

GRD uses a simplified flat-Earth ground range projection — not true orthorectification. Terrain correction still needs to be applied to GRD to get accurate geolocation over uneven terrain [10]. Starting from SLC allows more control and potentially higher accuracy, especially when precise orbits and high-quality DEMs are used, and is required for applications that need phase (InSAR, coherence, polarimetry).

For ship detection specifically, GRD + terrain correction is the most common workflow due to its simplicity, while SLC-based processing is used when polarimetric or coherence features are needed.

---

## Summary

| Concept | Description |
|---|---|
| Orthorectification | Repositioning image pixels to their true geographic locations, correcting for sensor geometry and terrain |
| Key distortions (SAR) | Foreshortening, layover, shadow — caused by slant-range geometry and terrain relief |
| Algorithm | Range-Doppler backward geocoding using orbit state vectors + DEM |
| Sentinel-1 SLC | Complex (I+Q) slant-range TOPS data; must be debursted, calibrated, and terrain-corrected |
| Key processing steps | TOPS Split → Apply Orbit → Calibrate → Deburst → Multilook → Terrain Correction |
| DEM | Required input; Copernicus DEM GLO-30 recommended for best accuracy |
| Output | Map-projected image with pixels at true geographic positions and calibrated backscatter |

---

## References

[1] Natural Resources Canada. *Radar Image Distortions*. [https://natural-resources.canada.ca/maps-tools-publications/satellite-elevation-air-photos/radar-image-distortions](https://natural-resources.canada.ca/maps-tools-publications/satellite-elevation-air-photos/radar-image-distortions)

[2] Detektia. *Radar Image Distortions and Their Significance in Terrain Analysis*. [https://detektia.com/en/insar/radar-image-distortions-significance-in-terrain-analysis/](https://detektia.com/en/insar/radar-image-distortions-significance-in-terrain-analysis/)

[3] ESA SNAP. *Range Doppler Terrain Correction Operator*. [https://step.esa.int/main/wp-content/help/versions/9.0.0/snap-toolboxes/org.esa.s1tbx.s1tbx.op.sar.processing.ui/operators/RangeDopplerGeocodingOp.html](https://step.esa.int/main/wp-content/help/versions/9.0.0/snap-toolboxes/org.esa.s1tbx.s1tbx.op.sar.processing.ui/operators/RangeDopplerGeocodingOp.html)

[4] ESA. *Guide to Sentinel-1 Geocoding*. [https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf](https://sentinels.copernicus.eu/documents/247904/1653442/Guide-to-Sentinel-1-Geocoding.pdf)

[5] Copernicus Data Space. *Sentinel-1 Documentation*. [https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel1.html](https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel1.html)

[6] SentiWiki. *Sentinel-1 Processing*. [https://sentiwiki.copernicus.eu/web/s1-processing](https://sentiwiki.copernicus.eu/web/s1-processing)

[7] ESA SNAP. *Sentinel-1 SLC to GRD Operator*. [https://step.esa.int/main/wp-content/help/versions/10.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.sentinel1.ui/operators/Sentinel1SLCtoGRD.html](https://step.esa.int/main/wp-content/help/versions/10.0.0/snap-toolboxes/eu.esa.microwavetbx.sar.op.sentinel1.ui/operators/Sentinel1SLCtoGRD.html)

[8] Filipponi, F. (2019). *Sentinel-1 GRD Preprocessing Workflow*. MDPI Proceedings. [https://www.mdpi.com/2504-3900/18/1/11](https://www.mdpi.com/2504-3900/18/1/11)

[9] NASA Earthdata. *Generate a Radiometrically Terrain Corrected Image using the Sentinel-1 Toolbox*. [https://www.earthdata.nasa.gov/learn/data-recipes/generate-radiometrically-terrain-corrected-image-using-sentinel-1-toolbox](https://www.earthdata.nasa.gov/learn/data-recipes/generate-radiometrically-terrain-corrected-image-using-sentinel-1-toolbox)

[10] Elise Colin. *What is the difference between GRD and GRD + Terrain correction?* Medium. [https://elisecolin.medium.com/what-is-the-difference-between-grd-and-grd-terrain-rectification-a2ca4fd20ce](https://elisecolin.medium.com/what-is-the-difference-between-grd-and-grd-terrain-rectification-a2ca4fd20ce)
