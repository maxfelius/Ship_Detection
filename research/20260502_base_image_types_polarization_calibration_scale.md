# Base Image Types: Polarization, Calibration Target, and Radiometric Scale

**Date:** 2026-05-02
**Context:** Clarify what the pipeline actually produces and what the available options mean, to inform future decisions about whether to change or extend the output types.

---

## Summary

- The pipeline produces **single-polarization (VV), sigma0-calibrated, dB-scaled GeoTIFFs**.
- Linear sigma0 is the intermediate product (steps 03–08); dB sigma0 is the final output (step 09).
- Polarization is configurable in `config/pipeline_config.yaml`; calibration target is also configurable but sigma0 is the only one currently implemented.

---

## Term Glossary

### Polarization — VV vs VH

Sentinel-1 transmits and receives radar pulses in two linear polarizations: Vertical (V) and Horizontal (H). IW SLC data ships as a dual-polarization product: **VV** (transmit vertical, receive vertical) and **VH** (transmit vertical, receive horizontal).

| | VV | VH |
|---|---|---|
| **Physical meaning** | Surface/volume scattering along the radar look direction; stronger specular return from smooth surfaces and metallic objects | Cross-polarized return; driven by volume scattering (vegetation, rough seas) or double-bounce depolarization |
| **Ship response** | Very strong — ships are metallic corner-reflectors with high co-polarized return | Moderate — ships still detectable but lower contrast relative to sea clutter |
| **Sea clutter** | Higher under moderate-to-high wind (Bragg scattering is co-pol dominant) | Lower — sea surface is a weaker cross-pol scatterer, giving better ship-to-clutter contrast in rough seas |
| **SNR** | Higher absolute signal | Lower absolute signal; thermal noise is relatively more significant |
| **Pros** | Higher ship DN values; robust in calm seas; industry standard for SAR ship detection | Better contrast in rough/windy conditions; recommended for ML models trained on noisy data |
| **Cons** | Sea clutter increases with wind, raising false-alarm rate | Lower SNR; thermal noise correction is more critical; fewer pre-trained models available |

**This pipeline:** VV only (`config/pipeline_config.yaml`, line 16). VH is gitignored by the burst selection step but can be enabled by changing the config.

---

### Calibration Target — Sigma0 vs Beta0 vs Gamma0

Raw Sentinel-1 DN values are proportional to a physical backscatter coefficient, but the exact relationship depends on which *reference area* is used for normalisation. Three conventions exist:

| Symbol | Full name | Reference area | Formula |
|--------|-----------|----------------|---------|
| **β0** | Beta naught | Slant-range area (1 m² in radar coordinates) | `|DN|² / β_LUT²` |
| **σ0** | Sigma naught | Ground-projected area (ellipsoid surface) | `|DN|² / σ_LUT²` |
| **γ0** | Gamma naught (RTC) | Area projected perpendicular to the radar look vector (terrain-flattened) | Requires a DEM; `σ0 / cos(θ_local)` |

#### Beta0 (β0)
- **What it is:** Radar brightness in slant-range geometry. No projection to ground yet.
- **Pros:** Simplest; no geometric assumptions; useful for raw radiometric studies.
- **Cons:** Artificially varies with incidence angle across the swath (near-range is brighter than far-range for the same physical target). Not suitable for cross-scene comparison.

#### Sigma0 (σ0)
- **What it is:** The standard "backscatter coefficient". Projects the slant-range area onto the reference ellipsoid using the incidence angle from the orbit/annotation XML.
- **Pros:** Removes most of the across-swath incidence angle trend; widely used; straightforward to compute from the calibration LUT bundled in the `.SAFE` file.
- **Cons:** Does not account for local terrain slope — hilly terrain still shows radiometric distortion (layover bright, shadow dark). This matters less over ocean.
- **This pipeline:** Sigma0 is the calibration target (`calibration_output: "sigma0"` in config; implemented in `pipeline/step_03_calibration.py`).

#### Gamma0 RTC (γ0)
- **What it is:** Terrain-flattened sigma0. Uses a DEM to estimate the *local* incidence angle at each pixel and corrects for terrain-induced radiometric distortion.
- **Pros:** Best radiometric accuracy over land; enables cross-scene, cross-date comparisons; preferred for land-use and deforestation applications.
- **Cons:** Requires a DEM (e.g. Copernicus DEM 30 m); adds significant processing complexity; over ocean the benefit is minimal because the sea surface is approximately flat.

**For ship detection over ocean, sigma0 is the right choice.** Gamma0 RTC is overkill for flat water and would add DEM dependency without meaningful benefit.

---

### Radiometric Scale — Linear vs Decibel (dB)

After calibration, sigma0 values are dimensionless power ratios. They can be stored as-is (linear) or log-transformed.

| | Linear | Decibel (dB) |
|---|---|---|
| **Formula** | `σ0 = |DN|² / LUT²` | `σ0_dB = 10 · log10(σ0)` |
| **Typical range (ocean)** | ~10⁻⁴ – 10⁻¹ | ~−40 to 0 dB |
| **Distribution** | Right-skewed (Rayleigh/Gamma); most pixels cluster near zero with a long bright tail | Approximately log-normal; more Gaussian-like; better dynamic range for visualisation |
| **Pros** | Preserves multiplicative speckle statistics; required for correct multi-look averaging and incoherent summing | Compresses dynamic range; visually interpretable; standard for display and thresholding; better fit for ML models expecting normalised input |
| **Cons** | Hard to visualise; dynamic range too wide for uint8 storage; ML models struggle with skewed distributions | Nonlinear: averaging dB values is mathematically wrong (should average linear first, then convert); log(0) is undefined (requires epsilon or masking) |

**This pipeline:**
- Steps 03–08 keep values in **linear** scale for numerically correct debursting, noise subtraction, masking, and geocoding.
- Step 09 converts to **dB** with clipping to [−30, 0] dB (configurable) for the final output GeoTIFF.

The clip range [−30, 0] dB maps to linear [0.001, 1.0]. Values outside this range are clamped, which removes noise-floor artefacts at the low end and saturated corner-reflectors at the high end.

---

## What the Pipeline Actually Produces

| Step | Output | Scale | Polarization | Format |
|------|--------|-------|--------------|--------|
| 03 | `*_sigma0.npz` | Linear σ0 | VV | NumPy compressed |
| 04 | `*_debursted.npz` | Linear σ0 | VV | NumPy compressed |
| 05 | `*_denoised.npz` | Linear σ0 − noise | VV | NumPy compressed |
| 06 | `*_valid.npz` | Linear σ0 (masked) | VV | NumPy compressed |
| 07 | `*_sea.npz` | Linear σ0 (sea only) | VV | NumPy compressed |
| 08 | `*_sigma0_geocoded.tif` | Linear σ0 | VV | GeoTIFF, EPSG:4326 |
| 09 | `*_sigma0_dB.tif` | σ0 dB, clipped [−30, 0] | VV | GeoTIFF, EPSG:4326, LZW |

---

## Outcome / Decision

The current choices (VV, sigma0, dB final output) are well-suited to open-ocean ship detection:

- **VV** gives the strongest ship return and is appropriate for the relatively calm North Sea / coastal scenes in the dataset.
- **Sigma0** is correct and sufficient — no DEM dependency needed for ocean processing.
- **Linear intermediate → dB final** is the correct order: numerically sound processing in linear, human/ML-friendly output in dB.

No changes recommended at this time. If the dataset expands to include rough-sea scenes or VH-band experiments, adding VH as a second channel and evaluating dual-pol ship contrast would be the natural next step.

---

## References

- ESA Sentinel-1 Level-1 Detailed Algorithm Definition (MPC-0307): defines β0, σ0, γ0 LUTs.
- Smalley, D. et al. (2019). *Sentinel-1 SAR backscatter analysis ready data preparation in Google Earth Engine*. Remote Sensing.
- Crisp, D.J. (2004). *The State-of-the-Art in Ship Detection in Synthetic Aperture Radar Imagery*. DSTO-RR-0272.
- ESA SNAP Toolbox documentation on radiometric calibration and terrain flattening.
