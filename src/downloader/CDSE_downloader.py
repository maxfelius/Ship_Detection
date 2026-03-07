from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .tool_requests import Session

CATALOGUE_BASE = "https://catalogue.dataspace.copernicus.eu/odata/v1"
BURSTS_URL = f"{CATALOGUE_BASE}/Bursts"
BURST_BY_ID_URL = BURSTS_URL + "({})"
BURST_DOWNLOAD_URL = BURST_BY_ID_URL + "/$value"


class CDSEDownloader:
    """
    Client for querying and downloading Sentinel-1 burst products from the
    Copernicus Data Space Ecosystem (CDSE).

    Wraps the OData Bursts catalogue and the processing-on-demand download
    endpoint. Authentication and token refresh are handled automatically via
    the Session class.
    """

    def __init__(self, username: str, password: str) -> None:
        self._session = Session(username, password)

    # ------------------------------------------------------------------
    # Catalogue queries
    # ------------------------------------------------------------------

    def query_bursts(
        self,
        *,
        date_start: str | datetime | None = None,
        date_end: str | datetime | None = None,
        burst_id: int | None = None,
        absolute_burst_id: int | None = None,
        parent_product_name: str | None = None,
        parent_product_type: str | None = None,
        parent_product_id: str | None = None,
        polarisation: str | None = None,
        operational_mode: str | None = None,
        swath: str | None = None,
        orbit_direction: str | None = None,
        platform: str | None = None,
        relative_orbit_number: int | None = None,
        datatake_id: int | None = None,
        geometry_wkt: str | None = None,
        top: int = 20,
        skip: int = 0,
        order_by: str | None = None,
        count: bool = False,
    ) -> dict[str, Any]:
        """
        Query the CDSE Bursts catalogue with optional filters.

        Parameters
        ----------
        date_start:
            Lower bound for ContentDate/Start (ISO-8601 string or datetime).
        date_end:
            Upper bound for ContentDate/Start (ISO-8601 string or datetime).
        burst_id:
            Relative burst identifier (integer).
        absolute_burst_id:
            Absolute burst identifier (integer).
        parent_product_name:
            Name of the parent SLC product.
        parent_product_type:
            Type of the parent product, e.g. ``'IW_SLC__1S'``, ``'EW_SLC__1S'``.
        parent_product_id:
            UUID of the parent SLC product.
        polarisation:
            Polarisation channel, e.g. ``'VV'``, ``'VH'``, ``'HH'``.
        operational_mode:
            SAR operational mode: ``'IW'`` or ``'EW'``.
        swath:
            Sub-swath identifier, e.g. ``'IW1'``, ``'IW2'``, ``'IW3'``.
        orbit_direction:
            ``'ASCENDING'`` or ``'DESCENDING'``.
        platform:
            Sentinel-1 platform serial: ``'A'`` or ``'B'``.
        relative_orbit_number:
            Relative orbit number (integer).
        datatake_id:
            Data-take identifier (integer).
        geometry_wkt:
            WKT geometry string for spatial intersection, e.g.
            ``'POLYGON((lon1 lat1, lon2 lat2, ...))'``.
        top:
            Maximum number of results to return (default 20, max 1000).
        skip:
            Number of results to skip for pagination (default 0, max 10000).
        order_by:
            OData orderby expression, e.g. ``'ContentDate/Start desc'``.
        count:
            Include total match count in the response.

        Returns
        -------
        dict
            Parsed JSON response from the catalogue.
        """
        filters: list[str] = []

        if date_start is not None:
            filters.append(
                f"ContentDate/Start gt {_fmt_date(date_start)}"
            )
        if date_end is not None:
            filters.append(
                f"ContentDate/Start lt {_fmt_date(date_end)}"
            )
        if burst_id is not None:
            filters.append(f"BurstId eq {burst_id}")
        if absolute_burst_id is not None:
            filters.append(f"AbsoluteBurstId eq {absolute_burst_id}")
        if parent_product_name is not None:
            filters.append(f"ParentProductName eq '{parent_product_name}'")
        if parent_product_type is not None:
            filters.append(f"ParentProductType eq '{parent_product_type}'")
        if parent_product_id is not None:
            filters.append(f"ParentProductId eq '{parent_product_id}'")
        if polarisation is not None:
            filters.append(f"PolarisationChannels eq '{polarisation}'")
        if operational_mode is not None:
            filters.append(f"OperationalMode eq '{operational_mode}'")
        if swath is not None:
            filters.append(f"SwathIdentifier eq '{swath}'")
        if orbit_direction is not None:
            filters.append(f"OrbitDirection eq '{orbit_direction}'")
        if platform is not None:
            filters.append(f"PlatformSerialIdentifier eq '{platform}'")
        if relative_orbit_number is not None:
            filters.append(f"RelativeOrbitNumber eq {relative_orbit_number}")
        if datatake_id is not None:
            filters.append(f"DatatakeID eq {datatake_id}")
        if geometry_wkt is not None:
            filters.append(
                f"OData.CSC.Intersects(area=geography'SRID=4326;{geometry_wkt}')"
            )

        params: dict[str, Any] = {"$top": top, "$skip": skip}
        if filters:
            params["$filter"] = " and ".join(filters)
        if order_by is not None:
            params["$orderby"] = order_by
        if count:
            params["$count"] = "true"

        response = self._session.get(BURSTS_URL, params=params)
        response.raise_for_status()
        return response.json()

    def get_burst_metadata(self, burst_uuid: str) -> dict[str, Any]:
        """
        Fetch metadata for a single burst by its catalogue UUID.

        Returns the parsed JSON object for that burst.
        """
        response = self._session.get(BURST_BY_ID_URL.format(burst_uuid))
        response.raise_for_status()
        return response.json()

    # ------------------------------------------------------------------
    # Download
    # ------------------------------------------------------------------

    def process_burst(self, burst_uuid: str, output_dir: str | Path) -> Path:
        """
        Download a single burst via the processing-on-demand endpoint.

        Triggers processing on the server, follows any redirect, streams the
        resulting zip file to ``output_dir``, and returns the saved path.

        Parameters
        ----------
        burst_uuid:
            UUID of the burst (``Id`` field from the catalogue).
        output_dir:
            Directory where the zip will be saved (created if absent).
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        response = self._session.post(
            BURST_DOWNLOAD_URL.format(burst_uuid),
            verify=False,
            allow_redirects=False,
            stream=True,
        )

        if 300 <= response.status_code < 400:
            redirect_url = response.headers["Location"]
            response = self._session.post(
                redirect_url,
                verify=False,
                allow_redirects=False,
                stream=True,
            )

        if response.status_code != 200:
            err_msg = (
                response.json()
                if response.headers.get("Content-Type") == "application/json"
                else response.text
            )
            raise RuntimeError(f"Failed to process burst:\n{err_msg}")

        try:
            zipfile_name = response.headers["Content-Disposition"].split("filename=")[1]
        except (KeyError, IndexError):
            zipfile_name = f"{burst_uuid}.zip"

        output_path = output_dir / zipfile_name
        with open(output_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)

        return output_path


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _fmt_date(value: str | datetime) -> str:
    """Return an ISO-8601 UTC string suitable for OData filter expressions."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return value
