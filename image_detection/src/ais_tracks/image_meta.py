import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import rasterio
from rasterio.crs import CRS
from rasterio.warp import transform_bounds

# Matches: YYYY-MM-DD-HH_MM _ YYYY-MM-DD-HH_MM
# Groups:  (1: first date)(2: first time) (3: second date)(4: second time)
_STEM_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})-(\d{2}_\d{2})_"
    r"(\d{4}-\d{2}-\d{2})-(\d{2}_\d{2})"
)


def extract_dates(image_path: Path) -> tuple[str, str]:
    """
    Derive (from_date, to_date) ISO-8601 strings from the image filename.

    The filename encodes two datetimes: the second one is used as to_date.
    from_date is 12 hours before to_date.

    Example stem:  2026-04-30-00_00_2026-04-30-23_59_Sentinel-1_...
    → to_date:   2026-04-30T23:59:00+00:00
    → from_date: 2026-04-30T11:59:00+00:00
    """
    m = _STEM_RE.search(image_path.stem)
    if not m:
        raise ValueError(
            f"Cannot parse datetime pair from filename: {image_path.name!r}\n"
            "Expected pattern: YYYY-MM-DD-HH_MM_YYYY-MM-DD-HH_MM"
        )
    date_str = m.group(3)
    hour, minute = m.group(4).split("_")
    to_dt = datetime(
        *[int(p) for p in date_str.split("-")],
        int(hour), int(minute), 0,
        tzinfo=timezone.utc,
    )
    from_dt = to_dt - timedelta(hours=12)
    fmt = "%Y-%m-%dT%H:%M:%S+00:00"
    return from_dt.strftime(fmt), to_dt.strftime(fmt)


def extract_polygon(image_path: Path) -> dict:
    """
    Return a GeoJSON Polygon of the image bounding box in EPSG:4326.
    Reprojects automatically if the source CRS is not already WGS84.
    """
    wgs84 = CRS.from_epsg(4326)
    with rasterio.open(image_path) as ds:
        b = ds.bounds
        src_crs = ds.crs

    if src_crs and src_crs.to_epsg() != 4326:
        left, bottom, right, top = transform_bounds(src_crs, wgs84, b.left, b.bottom, b.right, b.top)
    else:
        left, bottom, right, top = b.left, b.bottom, b.right, b.top

    return {
        "type": "Polygon",
        "coordinates": [[
            [left,  bottom],
            [right, bottom],
            [right, top],
            [left,  top],
            [left,  bottom],
        ]],
    }
