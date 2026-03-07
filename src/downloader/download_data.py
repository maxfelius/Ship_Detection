""" """

import json
import logging
import zipfile
from pathlib import Path

from .tool_requests import Session

logger = logging.getLogger(__name__)


class data:
    DOWNLOAD_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Bursts({})/$value"

    burst_id = None
    cache_path = Path(__file__).resolve().parent.parent.parent / "data/cache"
    raw_path = Path(__file__).resolve().parent.parent.parent / "data/raw/sentinel1"

    def __init__(self, username: str, password: str):
        logger.debug("Initialising data downloader (username=%s)", username)
        self.session = Session(username, password)

    def set_data(self, **kwargs):
        known_keys = {"burst_id", "cache_path", "raw_path"}

        if kwargs.get("burst_id"):
            self.burst_id = kwargs["burst_id"]
            logger.debug("set burst_id = %s", self.burst_id)

        if kwargs.get("cache_path") is not None:
            self.cache_path = Path(kwargs["cache_path"])
            logger.debug("set cache_path = %s", self.cache_path)

        if kwargs.get("raw_path") is not None:
            self.raw_path = Path(kwargs["raw_path"])
            logger.debug("set raw_path = %s", self.raw_path)

        for key, value in kwargs.items():
            if key not in known_keys:
                logger.debug("Ignored unknown kwarg: %s = %r", key, value)

    def _unpack(self, zip_path: Path) -> None:
        self.raw_path.mkdir(parents=True, exist_ok=True)
        logger.debug("Unpacking %s to %s", zip_path, self.raw_path)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(self.raw_path)
        logger.info("Unpacked %s to %s", zip_path.name, self.raw_path)

    def _index_path(self) -> Path:
        return self.cache_path / "index.json"

    def _load_index(self) -> dict:
        index_path = self._index_path()
        if index_path.exists():
            logger.debug("Loading cache index from %s", index_path)
            with open(index_path) as f:
                index = json.load(f)
            logger.debug("Cache index loaded with %d entry/entries", len(index))
            return index
        logger.debug("No cache index found at %s — starting empty", index_path)
        return {}

    def _save_index(self, index: dict) -> None:
        with open(self._index_path(), "w") as f:
            json.dump(index, f, indent=2)
        logger.debug("Cache index saved to %s", self._index_path())

    def is_cached(self, burst_id: str) -> bool:
        logger.debug("Checking cache for burst_id=%s", burst_id)
        index = self._load_index()
        if burst_id not in index:
            logger.debug("burst_id=%s not found in cache index", burst_id)
            return False
        cached_file = self.cache_path / index[burst_id]
        exists = cached_file.exists()
        if not exists:
            logger.debug("Cache index has entry for %s but file is missing: %s", burst_id, cached_file)
        else:
            logger.debug("Cache hit: burst_id=%s -> %s", burst_id, cached_file)
        return exists

    def process_burst(self, **kwargs) -> None:
        self.set_data(**kwargs)

        assert self.burst_id, "Burst ID is required!"

        if self.is_cached(self.burst_id):
            index = self._load_index()
            logger.info("Cache hit for burst %s — skipping download (%s)", self.burst_id, index[self.burst_id])
            return

        url = self.DOWNLOAD_URL.format(self.burst_id)
        logger.debug("Requesting burst %s from %s", self.burst_id, url)
        response = self.session.post(url, allow_redirects=False, stream=True)

        if 300 <= response.status_code < 400:
            redirect_url = response.headers["Location"]
            logger.debug("Redirecting to %s", redirect_url)
            response = self.session.post(redirect_url, allow_redirects=False, stream=True)

        if response.status_code != 200:
            err_msg = (
                response.json()
                if response.headers.get("Content-Type") == "application/json"
                else response.text
            )
            raise RuntimeError(f"Failed to process burst: \n{err_msg}")

        logger.info("Burst %s processed successfully", self.burst_id)

        try:
            zipfile_name = response.headers["Content-Disposition"].split("filename=")[1]
            logger.debug("Filename from Content-Disposition: %s", zipfile_name)
        except (KeyError, IndexError):
            zipfile_name = f"{self.burst_id}.zip"
            logger.debug("Content-Disposition missing — using fallback filename: %s", zipfile_name)

        self.cache_path.mkdir(parents=True, exist_ok=True)
        output_path = self.cache_path / zipfile_name
        logger.debug("Saving burst to %s", output_path)
        with open(output_path, "wb") as target_file:
            for chunk in response.iter_content(chunk_size=8192):
                target_file.write(chunk)
        logger.info("Burst saved to %s", output_path)

        index = self._load_index()
        index[self.burst_id] = zipfile_name
        logger.debug("Updating cache index: %s -> %s", self.burst_id, zipfile_name)
        self._save_index(index)

        self._unpack(output_path)
