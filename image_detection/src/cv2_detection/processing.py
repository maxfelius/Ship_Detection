import numpy as np
from rasterio.transform import xy


def normalize_to_uint8(data: np.ndarray) -> np.ndarray:
    """
    Stretch the 2nd–98th percentile of *valid* (non-zero, non-nan) pixels to 0–255.
    Zero/nan pixels stay 0 so they don't inflate the percentile baseline.
    """
    valid = data[(data != 0) & np.isfinite(data)]
    if valid.size == 0:
        return np.zeros_like(data, dtype=np.uint8)
    low, high = np.percentile(valid, [2, 98])
    if high == low:
        high = valid.max()
    if high == low:
        return np.zeros_like(data, dtype=np.uint8)
    stretched = np.clip((data - low) / (high - low) * 255, 0, 255)
    return stretched.astype(np.uint8)


def blobs_to_geojson(blobs: list[dict], transform, crs) -> dict:
    features = []
    for blob in blobs:
        # centroid_x is column (pixel x), centroid_y is row (pixel y)
        lon, lat = xy(transform, blob["centroid_y"], blob["centroid_x"])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {
                    "area_px": blob["area"],
                    "bbox_x": blob["x"],
                    "bbox_y": blob["y"],
                    "bbox_w": blob["w"],
                    "bbox_h": blob["h"],
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "name": "cv2_detections",
        "crs": {"type": "name", "properties": {"name": str(crs)}},
        "features": features,
    }
