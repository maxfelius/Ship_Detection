import hashlib
import json
from pathlib import Path

import requests


def get_mmsi_in_area(
    token: str,
    from_date: str,
    to_date: str,
    polygon: dict,
    url: str,
    cache_dir: Path,
) -> list[int]:
    """Return MMSIs active in the polygon during the time window, using a file cache."""
    cache_key = hashlib.md5(
        f"{from_date}|{to_date}|{json.dumps(polygon, sort_keys=True)}".encode()
    ).hexdigest()
    cache_path = cache_dir / f"mmsi_{cache_key}.json"

    if cache_path.exists():
        return json.loads(cache_path.read_text())

    response = requests.post(
        url,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
        json={"msgtimefrom": from_date, "msgtimeto": to_date, "polygon": polygon},
    )
    response.raise_for_status()
    mmsi_list = response.json()

    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(mmsi_list))

    return mmsi_list


def get_track(
    token: str,
    mmsi: int,
    from_date: str,
    to_date: str,
    tracks_url: str,
    cache_dir: Path,
) -> list[dict]:
    """Return raw track points for one vessel, using a file cache keyed by MMSI and time range."""
    safe_from = from_date.replace(":", "").replace("+", "p").replace("-", "")
    safe_to = to_date.replace(":", "").replace("+", "p").replace("-", "")
    cache_path = cache_dir / f"track_{mmsi}_{safe_from}_{safe_to}.json"

    if cache_path.exists():
        return json.loads(cache_path.read_text())

    url = f"{tracks_url}/{mmsi}/{from_date}/{to_date}"
    response = requests.get(
        url,
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
    )
    response.raise_for_status()
    points = response.json()

    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(points))

    return points
