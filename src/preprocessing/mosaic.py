""" """

import logging
from collections import defaultdict
from pathlib import Path

import rasterio
from rasterio.merge import merge

logger = logging.getLogger(__name__)


class mosaic:
    processed_path = Path(__file__).resolve().parent.parent.parent / "data/processed"
    output_path = Path(__file__).resolve().parent.parent.parent / "data/mosaic"

    def set_data(self, **kwargs):
        known_keys = {"processed_path", "output_path"}

        if kwargs.get("processed_path") is not None:
            self.processed_path = Path(kwargs["processed_path"])
            logger.debug("set processed_path = %s", self.processed_path)

        if kwargs.get("output_path") is not None:
            self.output_path = Path(kwargs["output_path"])
            logger.debug("set output_path = %s", self.output_path)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def _group_tiffs(self) -> dict[str, list[Path]]:
        """Group processed TIFFs by their shared suffix (polarization + data-take ID).

        For a file like S1C_SLC_20260307T060531_015792_IW1_VV_055012.SAFE.tiff
        the group key is 'VV_055012'.
        """
        groups: dict[str, list[Path]] = defaultdict(list)
        for tiff in sorted(self.processed_path.glob("*.tiff")):
            # Strip .SAFE.tiff or .tiff suffix to get the stem parts
            stem = tiff.name
            for suffix in (".SAFE.tiff", ".tiff"):
                if stem.endswith(suffix):
                    stem = stem[: -len(suffix)]
                    break
            parts = stem.split("_")
            if len(parts) >= 2:
                key = "_".join(parts[-2:])  # e.g. "VV_055012"
            else:
                key = stem
            groups[key].append(tiff)
            logger.debug("Assigned %s → group '%s'", tiff.name, key)

        logger.debug("Found %d group(s) in %s", len(groups), self.processed_path)
        return dict(groups)

    def _merge_group(self, key: str, tiff_paths: list[Path]) -> None:
        if len(tiff_paths) == 1:
            logger.info("Group '%s' has only one tile — skipping merge, copying as-is", key)
            src_path = tiff_paths[0]
            output_path = self.output_path / f"mosaic_{key}.tiff"
            self.output_path.mkdir(parents=True, exist_ok=True)
            with rasterio.open(src_path) as src:
                profile = src.profile.copy()
                data = src.read()
            with rasterio.open(output_path, "w", **profile) as dst:
                dst.write(data)
            logger.info("Saved single-tile mosaic to %s", output_path)
            return

        logger.info("Merging %d tile(s) for group '%s'", len(tiff_paths), key)
        datasets = [rasterio.open(p) for p in tiff_paths]
        try:
            mosaic_data, mosaic_transform = merge(datasets)
        finally:
            for ds in datasets:
                ds.close()

        profile = rasterio.open(tiff_paths[0]).profile.copy()
        profile.update(
            height=mosaic_data.shape[1],
            width=mosaic_data.shape[2],
            transform=mosaic_transform,
        )

        self.output_path.mkdir(parents=True, exist_ok=True)
        output_path = self.output_path / f"mosaic_{key}.tiff"
        with rasterio.open(output_path, "w", **profile) as dst:
            dst.write(mosaic_data)

        logger.info("Saved mosaic to %s", output_path)

    def run(self, **kwargs) -> None:
        self.set_data(**kwargs)
        groups = self._group_tiffs()
        if not groups:
            logger.warning("No .tiff files found in %s", self.processed_path)
            return
        for key, tiff_paths in groups.items():
            self._merge_group(key, tiff_paths)
        logger.info("Mosaic complete: %d group(s) processed", len(groups))
