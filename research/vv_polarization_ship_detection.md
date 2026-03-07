# VV Polarization for SAR Ship Detection

## Overview

Synthetic Aperture Radar (SAR) ship detection involves identifying vessels as bright targets against an ocean background. The choice of polarization significantly affects both the visibility of ships and the level of sea clutter. This document explains why VV (vertical transmit, vertical receive) polarization has become the dominant polarization in operational ship detection, while also honestly addressing its trade-offs compared to HH and cross-polarization channels.

---

## Why VV is Predominantly Used in Practice

### 1. Sentinel-1 and the Operational Data Reality

The most important practical reason VV is the de facto standard is satellite data availability. Sentinel-1, ESA's primary open-access SAR constellation, acquires ocean imagery in **Interferometric Wide (IW) swath mode** with **VV+VH dual polarization** as its default configuration over non-polar maritime areas [1]. Similarly, the older ERS-1 and ERS-2 missions (1991–2011) acquired exclusively in **C-band VV**, building up a large historical archive.

This means the overwhelming majority of freely available, large-scale SAR data for ship detection is VV-based. The most widely used ship detection benchmark datasets — including the SAR-Ship dataset and SSDD (SAR Ship Detection Dataset) — are derived predominantly from Sentinel-1 VV imagery [2]. Any model trained or evaluated for operational use is therefore largely built on VV data.

### 2. Superior Wake Detection

VV polarization is significantly better than HH for detecting **ship wakes** — the Kelvin wake and turbulent wake patterns left on the ocean surface [3]. This is because:

- At **C-band frequencies**, ocean surface backscatter is dominated by **Bragg scattering** from centimeter-scale capillary waves (ripples).
- VV polarization is **more sensitive to these small-scale surface waves** than HH polarization.
- HH backscatter decreases rapidly with increasing incidence angle, so ship wakes become effectively invisible in HH imagery at moderate-to-high incidence angles.
- VV maintains sufficient ocean surface backscatter across a wider range of incidence angles, keeping wakes detectable.

Wake detection is a critical indirect method for finding ships, especially **dark vessels** that may have disabled their AIS transponders, as the wake persists after the vessel has moved on [4].

### 3. Ocean Wind Field Monitoring

VV backscatter is more sensitive to wind-induced surface roughness than HH, making it the preferred polarization for **ocean wind speed retrieval** (e.g., via CMOD geophysical model functions) [5]. This dual utility — ship detection and environmental monitoring — makes VV a more operationally versatile choice.

### 4. VV+VH Combination for Maritime Surveillance

When dual-polarization data is available, the **VV+VH combination** is considered optimal for maritime surveillance [3]:

- **VH (cross-polarization)** highlights ships as very bright point targets against an extremely dark ocean background (ocean cross-pol backscatter is very low), giving high target-to-clutter ratios for direct ship detection.
- **VV** provides the ocean surface context needed for wake analysis and environmental awareness.

Together, the two channels are complementary: VV for the ocean surface, VH for the ship body itself. This is why Sentinel-1's VV+VH acquisition strategy is well-suited for maritime applications.

---

## The Physics: VV vs. HH for Direct Ship Detection

It is worth being accurate about the physics. For **direct detection of ship hulls** (not wakes), the literature is nuanced:

- **HH polarization** is cited in multiple studies as providing a **higher ship-to-sea contrast** for the ship body itself at C-band, because the ocean background (Bragg scatter) is *lower* in HH than in VV — meaning less clutter noise [3][6].
- **VV polarization** has a brighter ocean background due to stronger Bragg scattering, which can partially reduce the signal-to-clutter ratio (SCR) for the ship itself.
- However, ships are metallic structures that produce **strong double-bounce and surface scattering** in both polarizations, so they are generally bright in VV as well — the contrast is lower but ships remain detectable.

At **low-to-moderate incidence angles** (< 50°), cross-polarization (HV/VH) actually provides the highest SCR for ship detection. At **higher incidence angles**, HH offers the best ship-to-sea contrast [6].

In short: **HH is theoretically slightly better for direct ship body detection; VV is better for wake detection; VV is dominant in practice due to data availability.**

---

## Summary Table

| Criterion | VV | HH | VH/HV |
|---|---|---|---|
| Ocean Bragg clutter level | Higher | Lower | Very low |
| Direct ship-to-sea contrast | Moderate | High | Very high |
| Wake detection | Excellent | Poor | Poor |
| Wind speed estimation | Excellent | Good | N/A |
| Data availability (Sentinel-1) | Primary | Not acquired in IW | Secondary |
| Operational usage | Standard | Limited (X/L-band) | Complementary |

---

## Conclusion

VV polarization is the preferred polarization for ship detection in **operational SAR systems** primarily because:

1. It is the primary channel acquired by Sentinel-1 over oceans, making it the basis of nearly all large-scale training data and operational pipelines.
2. It is the only polarization capable of **reliable wake detection**, which is essential for dark vessel identification.
3. The **VV+VH combination** (standard in Sentinel-1 IW mode) provides a powerful dual-channel approach: VV for ocean context and wakes, VH for direct ship detection.
4. Its sensitivity to ocean surface wind roughness enables joint ship-detection and environmental monitoring.

While HH polarization may offer slightly better ship-to-sea contrast for direct hull detection at C-band, the practical dominance of VV in available data and its unique advantages for wake detection make it the de facto standard for ship detection research and operations.

---

## References

[1] ESA SentiWiki. *Sentinel-1 Mission Overview and Observation Scenario*. [https://sentiwiki.copernicus.eu/web/s1-mission](https://sentiwiki.copernicus.eu/web/s1-mission)

[2] Wang, Y., et al. (2021). *A Dual-Polarimetric SAR Ship Detection Dataset and a Memory-Augmented Autoencoder-Based Detection Method*. Sensors, 21(24), 8478. [https://pmc.ncbi.nlm.nih.gov/articles/PMC8709314/](https://pmc.ncbi.nlm.nih.gov/articles/PMC8709314/)

[3] Natural Resources Canada. *Oceans Applications: Ship Detection*. [https://natural-resources.canada.ca/maps-tools-and-publications/satellite-imagery-elevation-data-and-air-photos/educational-resources/tutorial-radar-polarimetry/oceans-applications/9553](https://natural-resources.canada.ca/maps-tools-and-publications/satellite-imagery-elevation-data-and-air-photos/educational-resources/tutorial-radar-polarimetry/oceans-applications/9553)

[4] Graziano, M. D., et al. (2021). *Towards Automatic Recognition of Wakes Generated by Dark Vessels in Sentinel-1 Images*. Remote Sensing, 13(10), 1955. [https://www.mdpi.com/2072-4292/13/10/1955](https://www.mdpi.com/2072-4292/13/10/1955)

[5] NASA Earthdata. *Synthetic Aperture Radar (SAR)*. [https://www.earthdata.nasa.gov/learn/earth-observation-data-basics/sar](https://www.earthdata.nasa.gov/learn/earth-observation-data-basics/sar)

[6] Marino, A., et al. (2012). *Improving Ship Detection with Polarimetric SAR based on Convolution between Co-polarization Channels*. PMC / Sensors. [https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3280856/](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3280856/)

[7] Li, J., et al. (2024). *Enhancement of Small Ship Detection Using Polarimetric Combination from Sentinel-1 Imagery*. Remote Sensing, 16(7), 1198. [https://www.mdpi.com/2072-4292/16/7/1198](https://www.mdpi.com/2072-4292/16/7/1198)

[8] NOAA SAR Users Manual. *Chapter 12: Ship and Wake Detection*. [https://www.sarusersmanual.com/ManualPDF/NOAASARManual_CH12_pg277-304.pdf](https://www.sarusersmanual.com/ManualPDF/NOAASARManual_CH12_pg277-304.pdf)
