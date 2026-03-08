""" """

import logging
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_bounds
from scipy.interpolate import griddata
from scipy.ndimage import map_coordinates

logger = logging.getLogger(__name__)

RAW_PATH = Path(__file__).resolve().parent.parent.parent / "data/raw/sentinel1"
AMPLITUDE_PATH = Path(__file__).resolve().parent.parent.parent / "data/amplitude"
PROCESSED_PATH = Path(__file__).resolve().parent.parent.parent / "data/processed"


class geocoding:
    raw_path = RAW_PATH
    amplitude_path = AMPLITUDE_PATH
    processed_path = PROCESSED_PATH

    def set_data(self, **kwargs):
        known_keys = {"raw_path", "amplitude_path", "processed_path"}

        if kwargs.get("raw_path") is not None:
            self.raw_path = Path(kwargs["raw_path"])
            logger.debug("set raw_path = %s", self.raw_path)

        if kwargs.get("amplitude_path") is not None:
            self.amplitude_path = Path(kwargs["amplitude_path"])
            logger.debug("set amplitude_path = %s", self.amplitude_path)

        if kwargs.get("processed_path") is not None:
            self.processed_path = Path(kwargs["processed_path"])
            logger.debug("set processed_path = %s", self.processed_path)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def _find_safe_dirs(self) -> list[Path]:
        safe_dirs = sorted(self.raw_path.glob("*.SAFE"))
        logger.debug("Found %d .SAFE director(ies) in %s", len(safe_dirs), self.raw_path)
        return safe_dirs

    def _find_annotation_xml(self, safe_dir: Path) -> Path:
        xmls = [p for p in (safe_dir / "annotation").iterdir() if p.suffix == ".xml"]
        if not xmls:
            raise FileNotFoundError(f"No annotation XML found in {safe_dir / 'annotation'}")
        return xmls[0]

    def _parse_gcps(self, annotation_xml: Path) -> list[tuple[float, float, float, float]]:
        tree = ElementTree.parse(annotation_xml)
        root = tree.getroot()
        gcps = []
        for gp in root.findall(".//geolocationGridPoint"):
            line = float(gp.findtext("line"))
            pixel = float(gp.findtext("pixel"))
            lat = float(gp.findtext("latitude"))
            lon = float(gp.findtext("longitude"))
            gcps.append((line, pixel, lat, lon))
        logger.debug("Parsed %d GCPs from %s", len(gcps), annotation_xml.name)
        return gcps

    def _geocode(self, safe_dir: Path) -> None:
        logger.info("Geocoding %s", safe_dir.name)

        annotation_xml = self._find_annotation_xml(safe_dir)

        amplitude_tiff = self.amplitude_path / (safe_dir.stem + ".tiff")
        if not amplitude_tiff.exists():
            raise FileNotFoundError(
                f"Amplitude TIFF not found: {amplitude_tiff}. Run amplitude extraction first."
            )
        with rasterio.open(amplitude_tiff) as ds:
            amplitude = ds.read(1).astype(np.float32)
            dims = {"height": ds.height, "width": ds.width}
        logger.debug("Loaded amplitude from %s: shape=%s", amplitude_tiff.name, amplitude.shape)

        raw_gcps = self._parse_gcps(annotation_xml)

        # Normalise annotation-relative line numbers to image-space rows
        min_line = min(g[0] for g in raw_gcps)
        gcp_rows = np.array([g[0] - min_line for g in raw_gcps])
        gcp_cols = np.array([g[1] for g in raw_gcps])
        gcp_lats = np.array([g[2] for g in raw_gcps])
        gcp_lons = np.array([g[3] for g in raw_gcps])

        min_lon, max_lon = gcp_lons.min(), gcp_lons.max()
        min_lat, max_lat = gcp_lats.min(), gcp_lats.max()
        out_height, out_width = dims["height"], dims["width"]

        # Build output lat/lon grid (north-to-south, west-to-east)
        out_lats = np.linspace(max_lat, min_lat, out_height)
        out_lons = np.linspace(min_lon, max_lon, out_width)
        out_lon_grid, out_lat_grid = np.meshgrid(out_lons, out_lats)
        out_pts = np.column_stack([out_lat_grid.ravel(), out_lon_grid.ravel()])

        # Inverse mapping: (lat, lon) → input (row, col) via scattered GCP interpolation
        logger.debug("Interpolating inverse GCP mapping for %d output pixels", out_pts.shape[0])
        geo_pts = np.column_stack([gcp_lats, gcp_lons])
        in_rows = griddata(geo_pts, gcp_rows, out_pts, method="linear").reshape(
            out_height, out_width
        )
        in_cols = griddata(geo_pts, gcp_cols, out_pts, method="linear").reshape(
            out_height, out_width
        )

        # Pixels outside the GCP convex hull come back as NaN
        valid = ~(np.isnan(in_rows) | np.isnan(in_cols))
        in_rows = np.where(valid, in_rows, 0).clip(0, dims["height"] - 1)
        in_cols = np.where(valid, in_cols, 0).clip(0, dims["width"] - 1)

        # Sample source image with bilinear interpolation
        dst_data = map_coordinates(
            amplitude, [in_rows, in_cols], order=1, mode="constant", cval=0.0
        )
        dst_data = dst_data.astype(np.float32)
        dst_data[~valid] = 0.0

        # Intensity in dB (band 2)
        intensity_db = (10 * np.log10(dst_data**2 + 1e-10)).astype(np.float32)
        intensity_db[~valid] = 0.0

        # Crop to valid-data bounding box to eliminate border nodata regions
        valid_rows = np.where(valid.any(axis=1))[0]
        valid_cols = np.where(valid.any(axis=0))[0]
        r0, r1 = valid_rows[0], valid_rows[-1] + 1
        c0, c1 = valid_cols[0], valid_cols[-1] + 1
        dst_data = dst_data[r0:r1, c0:c1]
        intensity_db = intensity_db[r0:r1, c0:c1]
        crop_max_lat, crop_min_lat = out_lats[r0], out_lats[r1 - 1]
        crop_min_lon, crop_max_lon = out_lons[c0], out_lons[c1 - 1]
        out_height, out_width = dst_data.shape

        # Write georeferenced GeoTIFF
        transform = from_bounds(
            crop_min_lon, crop_min_lat, crop_max_lon, crop_max_lat, out_width, out_height
        )
        self.processed_path.mkdir(parents=True, exist_ok=True)
        output_path = self.processed_path / (safe_dir.stem + ".tiff")
        with rasterio.open(
            output_path,
            "w",
            driver="GTiff",
            height=out_height,
            width=out_width,
            count=2,
            dtype=np.float32,
            crs=CRS.from_epsg(4326),
            transform=transform,
        ) as dst:
            dst.write(dst_data, 1)
            dst.write(intensity_db, 2)

        logger.info("Saved geocoded TIFF to %s", output_path)

    def run(self, **kwargs) -> None:
        self.set_data(**kwargs)
        safe_dirs = self._find_safe_dirs()
        if not safe_dirs:
            logger.warning("No .SAFE directories found in %s", self.raw_path)
            return
        for safe_dir in safe_dirs:
            self._geocode(safe_dir)
        logger.info("Geocoding complete: %d file(s) processed", len(safe_dirs))
