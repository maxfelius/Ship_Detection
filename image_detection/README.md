# Ship Detection — image_detection

A pipeline that detects ships in Sentinel-1 SAR GeoTIFF images, correlates detections with live AIS vessel data, and trains/runs a YOLO model for inference.

---

## Pipeline Overview

```
data/image/*.tiff
       │
       ├─ make detect   →  CV2 blob detection  →  data/cv2detections/{image}/
       ├─ make ais       →  AIS track fetch     →  data/ais/{image}/
       ├─ make match     →  Blob ↔ AIS match    →  data/detected_ships/{image}/
       │
       ├─ make train     →  YOLO fine-tune      →  data/model/runs/train/
       └─ make infer     →  YOLO inference      →  data/detected_ships/{image}/
```

Running `make all` executes detect → ais → match in sequence.

---

## Quick-Start: Processing a New Image

### Step 1 — Drop the image

Copy your Sentinel-1 GeoTIFF into:

```
image_detection/data/image/
```

The filename **must** contain two datetime pairs in this format:

```
YYYY-MM-DD-HH_MM_YYYY-MM-DD-HH_MM_<anything>.tiff
```

Example: `2026-04-30-00_00_2026-04-30-23_59_Sentinel-1_IW_VV+VH_VH_-_decibel_gamma0.tiff`

The pipeline reads the image bounds and filename dates automatically — no config edits needed.

> Only one image is processed at a time. If multiple `.tiff` / `.tif` files are present, the pipeline picks the first one alphabetically.

---

### Step 2 — Configure credentials (one-time setup)

Create `image_detection/.env`:

```
CLIENT_ID=your_barentswatch_client_id
CLIENT_SECRET=your_barentswatch_client_secret
```

Credentials are for the [Barentswatch AIS API](https://www.barentswatch.no/bwapi/). Required only for `make ais` and `make match`.

---

### Step 3 — Run the full pipeline

From the `image_detection/` directory:

```bash
make all
```

Or run each step individually:

| Command | What it does |
|---|---|
| `make detect` | CV2 blob detection on the image |
| `make ais` | Fetch AIS vessel tracks for the image area and time window |
| `make match` | Match detected blobs to AIS tracks |
| `make all` | Run detect → ais → match in sequence |

---

### Step 4 — Load results in QGIS

| Output | Path | Layer type |
|---|---|---|
| **CV2 detections** (all blobs) | `data/cv2detections/{image_stem}_detections.geojson` | Point |
| **Matched ships** (blobs + AIS info) | `data/detected_ships/{image_stem}/detected_ships.geojson` | Point |
| **AIS vessel tracks** | `data/ais/{image_stem}/*.geojson` (one file per MMSI) | LineString |

In QGIS: **Layer → Add Layer → Add Vector Layer**, then select the `.geojson` file.

The `detected_ships.geojson` has these properties per point:
- `label` — `"ship"` (AIS-confirmed) or `"unknown"`
- `matched` — `true` / `false`
- `mmsi` — vessel identifier (when matched)
- `ais_timestamp` — closest AIS ping time
- `nearest_distance_m` — distance to nearest AIS position

---

## YOLO Model

### Train

Requires matched detections in `data/detected_ships/` (run `make match` first).

```bash
make train
```

Downloads `yolov8n.pt` base weights to `data/model/` if not present, then fine-tunes on all matched ships. Trained weights are saved to `data/model/runs/train/weights/best.pt`.

### Infer

Drop images to run inference on into `data/inferred/raw/`, then:

```bash
make infer
```

Optional overrides:

```bash
make infer MODEL=data/model/runs/train/weights/last.pt CONF=0.3
```

For each image the pipeline runs automatically:
1. Fetch AIS tracks for the image area and time window
2. Run YOLO inference
3. Match detections to AIS tracks

Output per image: `data/inferred/processed/{image_stem}/detections.geojson`

The output GeoJSON has one Point feature per detection with these properties:

| Property | Description |
|---|---|
| `label` | `"ship"` (AIS-confirmed) or `"unconfirmed"` |
| `confidence` | YOLO detection confidence (0–1) |
| `matched` | Whether an AIS position was found within 1 km |
| `mmsi` | Vessel identifier (when matched) |
| `ais_timestamp` | Closest AIS ping time (when matched) |
| `nearest_distance_m` | Distance to nearest AIS position |
| `bbox_x/y/w/h` | Bounding box in image pixel coordinates |

Already-processed images are skipped on re-run.

---

## Project Structure

```
image_detection/
├── main.py                     # command dispatcher
├── Makefile                    # all entry points
├── .env                        # credentials (not in git)
├── docker/
│   └── Dockerfile
├── src/
│   ├── cv2_detection/          # blob detection (OpenCV)
│   │   ├── cv2_blobdetection.py
│   │   ├── processing.py
│   │   └── detect.py           # entry point for `make detect`
│   ├── ais_tracks/             # AIS data fetching (Barentswatch API)
│   │   ├── auth.py             # OAuth2 token with caching
│   │   ├── client.py           # mmsiinarea + tracks endpoints
│   │   ├── export.py           # save track GeoJSONs
│   │   ├── image_meta.py       # extract dates + polygon from image
│   │   └── fetch_ais.py        # entry point for `make ais`
│   ├── ship_matching/          # blob ↔ AIS matching
│   │   ├── matcher.py          # Haversine distance matching
│   │   ├── export.py           # GeoJSON + YOLO labels output
│   │   └── match_ships.py      # entry point for `make match`
│   └── yolo_detection/         # YOLO training and inference
│       ├── downloader.py       # fetch base yolov8n.pt weights
│       ├── trainer.py          # dataset build + fine-tune
│       ├── detector.py         # inference + GeoJSON export
│       ├── train_yolo.py       # entry point for `make train`
│       └── infer_yolo.py       # entry point for `make infer`
└── data/
    ├── image/                  # input GeoTIFFs
    ├── cv2detections/          # blob detection output
    ├── ais/
    │   ├── ais_config.yaml     # shared API endpoint config
    │   ├── cache/              # cached tokens and API responses
    │   └── {image_stem}/       # per-image AIS tracks + config
    ├── detected_ships/         # matched results + YOLO labels (training data)
    ├── inferred/
    │   ├── raw/                # input images for YOLO inference
    │   └── processed/
    │       └── {image_stem}/
    │           └── detections.geojson   # YOLO + AIS enriched output
    └── model/                  # YOLO weights and training runs
```

---

## Docker

Build the image (from `image_detection/`):

```bash
make docker-build
```

Run any pipeline step inside the container:

```bash
make docker-detect
make docker-ais
make docker-match
make docker-train
```

The `data/` directory is mounted at runtime — outputs land on the host at `image_detection/data/`.

---

## Data Flow Details

### Date window

The filename datetime pair `YYYY-MM-DD-HH_MM_YYYY-MM-DD-HH_MM` defines the image acquisition window. The second datetime becomes `to_date`; `from_date` is automatically set 12 hours earlier. This window is used to query AIS positions.

### AIS caching

API responses are cached in `data/ais/cache/` using content-keyed filenames. Re-running `make ais` on the same image reuses the cache and skips network calls. Delete `data/ais/cache/` to force a fresh fetch.

### Per-image AIS config

Each time `make ais` runs, it writes `data/ais/{image_stem}/ais_config.yaml` containing the API settings plus the derived `from_date`, `to_date`, and bounding polygon for that image. This file is a record of exactly which query was run.

### Matching logic

`make match` loads all AIS track points from `data/ais/{image_stem}/` and finds the closest AIS position (in metres, Haversine) for each CV2 blob centroid. Blobs within the match threshold are labelled `ship`; the rest are labelled `unknown`.

---

## Requirements

- Python 3.13+
- Dependencies: `numpy`, `scipy`, `rasterio`, `geopandas`, `opencv-python-headless`, `torch`, `ultralytics`, `pyyaml`, `python-dotenv`, `requests`
- Barentswatch AIS API credentials for `make ais` / `make match`
