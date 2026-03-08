""" """

import logging
from pathlib import Path

import geopandas as gpd
import rasterio
from rasterio.mask import mask

logger = logging.getLogger(__name__)


class clip_image:
    mosaic_path = Path(__file__).resolve().parent.parent.parent / "data/mosaic"
    water_polygon_path = Path(__file__).resolve().parent.parent.parent / "data/water_polygon"
    output_path = Path(__file__).resolve().parent.parent.parent / "data/clipped"

    def set_data(self, **kwargs):
        known_keys = {"mosaic_path", "water_polygon_path", "output_path"}

        if kwargs.get("mosaic_path") is not None:
            self.mosaic_path = Path(kwargs["mosaic_path"])
            logger.debug("set mosaic_path = %s", self.mosaic_path)

        if kwargs.get("water_polygon_path") is not None:
            self.water_polygon_path = Path(kwargs["water_polygon_path"])
            logger.debug("set water_polygon_path = %s", self.water_polygon_path)

        if kwargs.get("output_path") is not None:
            self.output_path = Path(kwargs["output_path"])
            logger.debug("set output_path = %s", self.output_path)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def _find_shapefile(self) -> Path:
        shapefiles = sorted(self.water_polygon_path.rglob("*.shp"))
        if not shapefiles:
            raise FileNotFoundError(f"No .shp file found under {self.water_polygon_path}")
        if len(shapefiles) > 1:
            logger.warning("Multiple .shp files found — using %s", shapefiles[0])
        return shapefiles[0]

    def _find_tiffs(self) -> list[Path]:
        tiffs = sorted(self.mosaic_path.glob("*.tiff"))
        logger.debug("Found %d .tiff file(s) in %s", len(tiffs), self.mosaic_path)
        return tiffs

    def _load_geometries(self, shp_path: Path, target_crs: str) -> list[dict]:
        """Load shapefile geometries, reprojecting to target CRS if needed."""
        gdf = gpd.read_file(shp_path)
        if gdf.crs is None or gdf.crs.to_wkt() != target_crs:
            gdf = gdf.to_crs(target_crs)
        geometries = [geom.__geo_interface__ for geom in gdf.geometry]
        logger.debug("Loaded %d geometry/geometries from %s", len(geometries), shp_path.name)
        return geometries

    def _clip(self, tiff_path: Path, shp_path: Path) -> None:
        with rasterio.open(tiff_path) as src:
            geometries = self._load_geometries(shp_path, src.crs.wkt)
            clipped, clipped_transform = mask(src, geometries, crop=True, nodata=0.0)
            profile = src.profile.copy()

        profile.update(
            height=clipped.shape[1],
            width=clipped.shape[2],
            transform=clipped_transform,
            nodata=0.0,
        )

        self.output_path.mkdir(parents=True, exist_ok=True)
        output_path = self.output_path / tiff_path.name
        with rasterio.open(output_path, "w", **profile) as dst:
            dst.write(clipped)

        logger.info("Clipped %s → %s", tiff_path.name, output_path)

    def run(self, **kwargs) -> None:
        self.set_data(**kwargs)
        tiffs = self._find_tiffs()
        if not tiffs:
            logger.warning("No .tiff files found in %s", self.mosaic_path)
            return
        shp_path = self._find_shapefile()
        logger.info("Using shapefile: %s", shp_path.name)
        for tiff_path in tiffs:
            self._clip(tiff_path, shp_path)
        logger.info("Clipping complete: %d file(s) processed", len(tiffs))
