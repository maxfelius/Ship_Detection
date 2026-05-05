import json
import math
from pathlib import Path


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two WGS84 points."""
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def load_blobs(geojson_path: Path) -> list[dict]:
    data = json.loads(geojson_path.read_text())
    return [
        {
            "lon": f["geometry"]["coordinates"][0],
            "lat": f["geometry"]["coordinates"][1],
            **f["properties"],
        }
        for f in data["features"]
    ]


def load_ais_points(ais_dir: Path) -> list[dict]:
    """Flatten all *_track.geojson files into a list of individual AIS position dicts."""
    points = []
    for track_file in sorted(ais_dir.glob("*_track.geojson")):
        data = json.loads(track_file.read_text())
        for feature in data["features"]:
            props = feature["properties"]
            mmsi = props["mmsi"]
            timestamps = props.get("timestamps", [])
            for i, (lon, lat) in enumerate(feature["geometry"]["coordinates"]):
                points.append(
                    {
                        "mmsi": mmsi,
                        "lat": lat,
                        "lon": lon,
                        "timestamp": timestamps[i] if i < len(timestamps) else None,
                    }
                )
    return points


def match_blobs_to_ais(
    blobs: list[dict],
    ais_points: list[dict],
    max_distance_m: float = 1000.0,
) -> list[dict]:
    """
    For each blob, find the nearest AIS position by Haversine distance.
    Blobs within max_distance_m of any AIS point are marked as matched.
    """
    results = []
    for blob in blobs:
        best_dist = float("inf")
        best_ais = None
        for ais in ais_points:
            d = _haversine_m(blob["lat"], blob["lon"], ais["lat"], ais["lon"])
            if d < best_dist:
                best_dist = d
                best_ais = ais

        matched = best_dist <= max_distance_m
        results.append(
            {
                **blob,
                "matched": matched,
                "mmsi": best_ais["mmsi"] if matched else None,
                "ais_timestamp": best_ais["timestamp"] if matched else None,
                "nearest_distance_m": round(best_dist, 1),
            }
        )
    return results
