import cv2
import numpy as np


def detect_blobs(image: np.ndarray, threshold: int = 127, min_area: int = 10) -> list[dict]:
    """
    Detect bright blobs in a uint8 grayscale image.

    Returns a list of dicts with keys: x, y, w, h, area, centroid_x, centroid_y.
    (x, y) is the top-left corner of the bounding box in pixel coordinates.
    """
    _, binary = cv2.threshold(image, threshold, 255, cv2.THRESH_BINARY)
    num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)

    blobs = []
    for i in range(1, num_labels):  # skip background label 0
        x, y, w, h, area = stats[i]
        if area < min_area:
            continue
        blobs.append(
            {
                "x": int(x),
                "y": int(y),
                "w": int(w),
                "h": int(h),
                "area": int(area),
                "centroid_x": float(centroids[i][0]),
                "centroid_y": float(centroids[i][1]),
            }
        )
    return blobs
