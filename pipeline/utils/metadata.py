"""Scene ID parsing and manifest helpers for S1C burst-level .SAFE products."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional


# Expected filename pattern for these burst-level .SAFE directories:
# S1C_SLC_{date}T{time}_{burst_id}_{subswath}_{pol}_{take}.SAFE
SAFE_PATTERN = re.compile(
    r"^(?P<mission>S1[ABC])_SLC_(?P<date>\d{8})T(?P<time>\d{6})_"
    r"(?P<burst_id>\d+)_(?P<subswath>IW[123])_(?P<pol>V[VH]|H[HV])_"
    r"(?P<take>\d+)\.SAFE$"
)


def parse_safe_name(safe_name: str) -> Optional[dict]:
    """
    Parse a burst-level SAFE directory name.
    Returns a dict of components, or None if the name doesn't match.
    """
    m = SAFE_PATTERN.match(safe_name)
    if not m:
        return None
    d = m.groupdict()
    d["acquisition_datetime"] = (
        f"{d['date'][:4]}-{d['date'][4:6]}-{d['date'][6:8]}"
        f"T{d['time'][:2]}:{d['time'][2:4]}:{d['time'][4:6]}Z"
    )
    return d


def get_footprint_from_manifest(manifest_path: Path) -> Optional[list]:
    """
    Extract footprint bounding box [min_lon, min_lat, max_lon, max_lat]
    from a manifest.safe file.
    """
    ns = {
        "safe": "http://www.esa.int/safe/sentinel-1.0",
        "gml": "http://www.opengis.net/gml",
    }
    try:
        tree = ET.parse(manifest_path)
        root = tree.getroot()
        coords_el = root.find(".//gml:coordinates", ns)
        if coords_el is None:
            # Try without namespace
            coords_el = root.find(".//{http://www.opengis.net/gml}coordinates")
        if coords_el is None or not coords_el.text:
            return None

        # Coordinates format: "lon lat,lon lat,..."
        pairs = coords_el.text.strip().split(",")
        lons, lats = [], []
        for pair in pairs:
            parts = pair.strip().split()
            if len(parts) >= 2:
                lons.append(float(parts[0]))
                lats.append(float(parts[1]))

        if not lons:
            return None
        return [min(lons), min(lats), max(lons), max(lats)]
    except Exception:
        return None


def get_annotation_xml(safe_dir: Path) -> Optional[Path]:
    """Find the annotation XML file in a SAFE directory."""
    ann_dir = safe_dir / "annotation"
    if not ann_dir.exists():
        return None
    xmls = [p for p in ann_dir.iterdir() if p.suffix == ".xml"]
    if not xmls:
        return None
    return xmls[0]


def get_calibration_xml(safe_dir: Path) -> Optional[Path]:
    """Find the calibration XML file."""
    cal_dir = safe_dir / "annotation" / "calibration"
    if not cal_dir.exists():
        return None
    xmls = [p for p in cal_dir.glob("calibration-*.xml")]
    if not xmls:
        return None
    return xmls[0]


def get_noise_xml(safe_dir: Path) -> Optional[Path]:
    """Find the noise XML file."""
    cal_dir = safe_dir / "annotation" / "calibration"
    if not cal_dir.exists():
        return None
    xmls = [p for p in cal_dir.glob("noise-*.xml")]
    if not xmls:
        return None
    return xmls[0]


def get_measurement_tiff(safe_dir: Path) -> Optional[Path]:
    """Find the measurement TIFF file."""
    meas_dir = safe_dir / "measurement"
    if not meas_dir.exists():
        return None
    tiffs = list(meas_dir.glob("*.tiff"))
    if not tiffs:
        return None
    return tiffs[0]
