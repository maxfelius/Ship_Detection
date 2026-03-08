""" """

import logging
from pathlib import Path

import numpy as np
import rasterio

logger = logging.getLogger(__name__)

RAW_PATH = Path(__file__).resolve().parent.parent.parent / "data/raw/sentinel1"
AMPLITUDE_PATH = Path(__file__).resolve().parent.parent.parent / "data/amplitude"


class amplitude:
    raw_path = RAW_PATH
    amplitude_path = AMPLITUDE_PATH

    def set_data(self, **kwargs):
        known_keys = {"raw_path", "amplitude_path"}

        if kwargs.get("raw_path") is not None:
            self.raw_path = Path(kwargs["raw_path"])
            logger.debug("set raw_path = %s", self.raw_path)

        if kwargs.get("amplitude_path") is not None:
            self.amplitude_path = Path(kwargs["amplitude_path"])
            logger.debug("set amplitude_path = %s", self.amplitude_path)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def _find_safe_dirs(self) -> list[Path]:
        safe_dirs = sorted(self.raw_path.glob("*.SAFE"))
        logger.debug("Found %d .SAFE director(ies) in %s", len(safe_dirs), self.raw_path)
        return safe_dirs

    def _find_measurement_tiff(self, safe_dir: Path) -> Path:
        tiffs = list((safe_dir / "measurement").glob("*.tiff"))
        if not tiffs:
            raise FileNotFoundError(f"No measurement TIFF found in {safe_dir / 'measurement'}")
        return tiffs[0]

    def _compute_amplitude(self, tiff_path: Path) -> tuple[np.ndarray, int, int]:
        with rasterio.open(tiff_path) as ds:
            if ds.count == 2:
                I = ds.read(1).astype(np.float32)
                Q = ds.read(2).astype(np.float32)
                amp = np.sqrt(I**2 + Q**2)
            else:
                amp = np.abs(ds.read(1).astype(np.complex64))
            height, width = ds.height, ds.width
        logger.debug("Computed amplitude from %s: shape=%s", tiff_path.name, amp.shape)
        return amp, height, width

    def _process(self, safe_dir: Path) -> None:
        logger.info("Computing amplitude for %s", safe_dir.name)
        tiff_path = self._find_measurement_tiff(safe_dir)
        amp, height, width = self._compute_amplitude(tiff_path)

        intensity_db = (10 * np.log10(amp**2 + 1e-10)).astype(np.float32)

        self.amplitude_path.mkdir(parents=True, exist_ok=True)
        output_path = self.amplitude_path / (safe_dir.stem + ".tiff")
        with rasterio.open(
            output_path,
            "w",
            driver="GTiff",
            height=height,
            width=width,
            count=2,
            dtype=np.float32,
        ) as dst:
            dst.write(amp, 1)
            dst.write(intensity_db, 2)
        logger.info("Saved amplitude TIFF to %s", output_path)

    def run(self, **kwargs) -> None:
        self.set_data(**kwargs)
        safe_dirs = self._find_safe_dirs()
        if not safe_dirs:
            logger.warning("No .SAFE directories found in %s", self.raw_path)
            return
        for safe_dir in safe_dirs:
            self._process(safe_dir)
        logger.info("Amplitude extraction complete: %d file(s) processed", len(safe_dirs))
