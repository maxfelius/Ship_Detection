from __future__ import annotations

from datetime import datetime
from typing import Any

from .CDSE_downloader import CDSEDownloader

_PAGE_SIZE = 1000  # maximum allowed by the CDSE API


class BurstFetcher:
    """
    Callable wrapper around CDSEDownloader that fetches *all* matching burst
    records from the CDSE Bursts catalogue, handling pagination automatically.

    Usage
    -----
    ::

        fetcher = BurstFetcher(username="you@example.com", password="secret")

        bursts = fetcher(
            burst_id=15804,
            swath="IW2",
            date_start="2024-08-01",
            date_end="2024-08-15",
            parent_product_type="IW_SLC__1S",
            polarisation="VV",
            orbit_direction="DESCENDING",
            order_by="ContentDate/Start",
        )
    """

    def __init__(self, username: str, password: str) -> None:
        self._downloader = CDSEDownloader(username, password)

    def __call__(
        self,
        *,
        burst_id: int | None = None,
        absolute_burst_id: int | None = None,
        swath: str | None = None,
        date_start: str | datetime | None = None,
        date_end: str | datetime | None = None,
        parent_product_name: str | None = None,
        parent_product_type: str | None = None,
        parent_product_id: str | None = None,
        polarisation: str | None = None,
        operational_mode: str | None = None,
        orbit_direction: str | None = None,
        platform: str | None = None,
        relative_orbit_number: int | None = None,
        datatake_id: int | None = None,
        geometry_wkt: str | None = None,
        order_by: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Fetch all bursts matching the given filters.

        Pagination is handled automatically — the method issues as many
        catalogue requests as needed and returns the combined list.

        Parameters
        ----------
        burst_id:
            Relative burst identifier (integer).
        absolute_burst_id:
            Absolute burst identifier (integer).
        swath:
            Sub-swath identifier, e.g. ``'IW1'``, ``'IW2'``, ``'IW3'``.
        date_start:
            Lower bound for ContentDate/Start (ISO-8601 string or datetime).
        date_end:
            Upper bound for ContentDate/Start (ISO-8601 string or datetime).
        parent_product_name:
            Name of the parent SLC product.
        parent_product_type:
            Type of the parent product, e.g. ``'IW_SLC__1S'``.
        parent_product_id:
            UUID of the parent SLC product.
        polarisation:
            Polarisation channel, e.g. ``'VV'``, ``'VH'``, ``'HH'``.
        operational_mode:
            SAR operational mode: ``'IW'`` or ``'EW'``.
        orbit_direction:
            ``'ASCENDING'`` or ``'DESCENDING'``.
        platform:
            Sentinel-1 platform serial: ``'A'`` or ``'B'``.
        relative_orbit_number:
            Relative orbit number (integer).
        datatake_id:
            Data-take identifier (integer).
        geometry_wkt:
            WKT geometry for spatial intersection.
        order_by:
            OData orderby expression, e.g. ``'ContentDate/Start'``.

        Returns
        -------
        list[dict]
            All matching burst records (``value`` entries from the catalogue).
        """
        shared_kwargs = dict(
            burst_id=burst_id,
            absolute_burst_id=absolute_burst_id,
            swath=swath,
            date_start=date_start,
            date_end=date_end,
            parent_product_name=parent_product_name,
            parent_product_type=parent_product_type,
            parent_product_id=parent_product_id,
            polarisation=polarisation,
            operational_mode=operational_mode,
            orbit_direction=orbit_direction,
            platform=platform,
            relative_orbit_number=relative_orbit_number,
            datatake_id=datatake_id,
            geometry_wkt=geometry_wkt,
            order_by=order_by,
            top=_PAGE_SIZE,
            count=True,
        )

        all_bursts: list[dict[str, Any]] = []
        skip = 0

        while True:
            page = self._downloader.query_bursts(skip=skip, **shared_kwargs)
            records = page.get("value", [])
            all_bursts.extend(records)

            if len(records) < _PAGE_SIZE:
                break

            skip += _PAGE_SIZE

        return all_bursts
