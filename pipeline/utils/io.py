"""Shared I/O helpers: load/save npz, tif, json."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_bounds


def load_json(path: Path) -> Any:
    """Load a JSON file."""
    with open(path, "r") as f:
        return json.load(f)


def save_json(data: Any, path: Path) -> None:
    """Save data as JSON (pretty-printed)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, default=str)


def load_npz(path: Path) -> dict:
    """Load a compressed numpy archive and return as dict."""
    data = np.load(path)
    return {k: data[k] for k in data.files}


def save_npz(path: Path, **arrays) -> None:
    """Save arrays to a compressed numpy archive."""
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **arrays)


def load_npy(path: Path) -> np.ndarray:
    """Load a numpy array file."""
    return np.load(path)


def save_npy(path: Path, array: np.ndarray) -> None:
    """Save a numpy array to .npy format."""
    path.parent.mkdir(parents=True, exist_ok=True)
    np.save(path, array)


def save_geotiff(
    path: Path,
    arrays: list,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    crs_epsg: int = 4326,
    nodata: float = float("nan"),
    compression: str = "LZW",
    tags: dict = None,
) -> None:
    """Write one or more 2D arrays to a multi-band GeoTIFF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not arrays:
        raise ValueError("No arrays provided")

    height, width = arrays[0].shape
    transform = from_bounds(min_lon, min_lat, max_lon, max_lat, width, height)

    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=len(arrays),
        dtype=np.float32,
        crs=CRS.from_epsg(crs_epsg),
        transform=transform,
        compress=compression,
        nodata=nodata,
    ) as dst:
        for i, arr in enumerate(arrays, start=1):
            dst.write(arr.astype(np.float32), i)
        if tags:
            dst.update_tags(**tags)
