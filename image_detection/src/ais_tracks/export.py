import json
from pathlib import Path


def track_to_geojson(mmsi: int, points: list[dict]) -> dict:
    coordinates = [[p["longitude"], p["latitude"]] for p in points]
    timestamps = [p["msgtime"] for p in points]
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": coordinates},
                "properties": {
                    "mmsi": mmsi,
                    "timestamps": timestamps,
                    "start_time": timestamps[0] if timestamps else None,
                    "end_time": timestamps[-1] if timestamps else None,
                    "point_count": len(points),
                },
            }
        ],
    }


def save_track(mmsi: int, points: list[dict], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{mmsi}_track.geojson"
    out_path.write_text(json.dumps(track_to_geojson(mmsi, points), indent=2))
    return out_path
