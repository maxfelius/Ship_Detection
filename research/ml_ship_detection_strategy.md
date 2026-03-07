# ML Ship Detection from SAR Amplitude GeoTIFFs: Models, Data, and MLOps

## Problem Setup

**Input**: Single-channel amplitude GeoTIFF (processed Sentinel-1 SLC, VV or VV+VH), with lat/lon embedded.
**Task**: Detect ships at sea — output bounding boxes (or pixel masks) over ship targets.
**Labels**: Derived from AIS data matched to SAR acquisition timestamps.
**Goal**: A continuously improving production model with professional MLOps practices.

---

## Part 1: Model Selection

### The Detection Taxonomy

There are three levels of detection you can do:

| Level | Output | Models | Use case |
|---|---|---|---|
| **Object detection** | Bounding boxes (HBB or OBB) | YOLO, Faster R-CNN, DETR | Most common, fast inference |
| **Instance segmentation** | Pixel-level ship masks | Mask R-CNN, YOLOv8-seg | Ship size/shape estimation |
| **Semantic segmentation** | Per-pixel sea/ship class | U-Net, SegFormer | Dense scenes, no count needed |

For ship detection, **object detection with oriented bounding boxes (OBB)** is the standard approach — ships are elongated and can appear at any angle.

---

### Model A: YOLO (You Only Look Once) — v8 / v9 / v11

**Architecture**: Single-stage anchor-based (v5–v8) or anchor-free (v8+) convolutional detector. Backbone (CSPDarknet or similar) → Neck (FPN+PAN) → Detection head.

```
Image → Backbone (feature extraction) → Neck (multi-scale fusion) → Head (boxes + scores)
```

YOLOv8 introduced native **OBB support** (`yolov8-obb`) — outputs rotated bounding boxes with angle θ, critical for ships. YOLOv11 (Ultralytics, 2024) further improves accuracy/speed trade-off.

**Pros**:
- Fastest inference (real-time on GPU, deployable on edge)
- Well-maintained ecosystem (Ultralytics), extensive documentation
- Native OBB mode for oriented ship detection
- Easy to fine-tune on custom SAR data
- Dominates the SAR ship detection literature [1][2]
- Supports multi-scale detection for both small and large ships
- One-line training + export to ONNX/TensorRT

**Cons**:
- Struggles with very small targets (< 5 px) without modifications
- Less accurate than two-stage detectors at high IoU thresholds
- Dense ship scenes (ports) cause missed detections or duplicates
- Anchor design still requires tuning for SAR-specific ship sizes

**Best for**: Production deployment, real-time inference, first baseline model.

---

### Model B: Faster R-CNN (with RoI Align)

**Architecture**: Two-stage. Region Proposal Network (RPN) generates candidate regions → RoI Align crops features → Classification + regression head refines boxes.

```
Image → Backbone (ResNet50/101) → FPN → RPN (proposals) → RoI Align → Head (class + box)
```

Extended to rotated boxes via **Rotated Faster R-CNN** (available in MMRotate/Detectron2).

**Pros**:
- Higher accuracy than YOLO at tight IoU thresholds (mAP@0.75)
- RPN provides good recall for small and dense targets
- Well-studied, interpretable two-stage design
- Strong pretrained backbones (ImageNet, COCO) transfer well

**Cons**:
- ~5–10× slower than YOLO (not real-time without strong GPU)
- Higher memory footprint
- More complex to train and tune
- Less active development than YOLO/DETR lines

**Best for**: Offline processing, high-accuracy analysis where inference speed is not critical.

---

### Model C: RT-DETR / Deformable DETR (Transformer-based)

**Architecture**: Encoder-decoder transformer. Image features from CNN backbone → Transformer encoder with deformable attention → Decoder with learned object queries → Direct set prediction (no NMS needed).

```
Image → ResNet/Swin backbone → Deformable attention encoder → Decoder (N queries) → Boxes + classes
```

**RT-DETR** (Real-Time DETR, 2023) matches or beats YOLOv8 at the same FPS while eliminating NMS as a post-processing step.

**Pros**:
- No NMS — removes a major hyperparameter and failure mode in dense scenes
- Global attention captures long-range context (useful for convoy detection)
- State-of-the-art accuracy on COCO benchmarks
- RT-DETR is genuinely real-time capable
- Naturally handles scale variation via multi-scale deformable attention

**Cons**:
- Requires significantly more training data and epochs to converge
- Higher GPU memory during training
- Less battle-tested on SAR-specific literature than YOLO
- OBB support less mature than YOLO's dedicated OBB mode

**Best for**: Scenes with dense shipping, when you want to avoid NMS tuning.

---

### Model D: Swin Transformer + YOLO Hybrid (ST-YOLO)

Recent SAR-specific papers (2023–2024) replace YOLO's CNN backbone with a **Swin Transformer** — a hierarchical vision transformer that captures both local and global features. Combined with channel/spatial attention mechanisms (CBAM, CA).

**Pros**:
- Swin backbone is stronger than CNN backbones on complex backgrounds
- Better global context for distinguishing ships from sea clutter
- Shown to outperform standard YOLO on SAR datasets with complex backgrounds [3]

**Cons**:
- Much higher computational cost than standard YOLO
- Larger model — harder to deploy on edge
- Requires large SAR datasets to realise the benefit of the transformer backbone

**Best for**: High-clutter coastal scenes, when accuracy matters more than speed.

---

### Model E: U-Net (Segmentation baseline)

**Architecture**: Symmetric encoder-decoder with skip connections. Pixel-level binary classification: ship vs. sea.

**Pros**:
- Extremely simple to implement and train
- Works well even with small training sets
- Directly produces ship masks (useful for size estimation)
- Low inference cost

**Cons**:
- Does not distinguish individual ships in dense scenes (connected components needed post-hoc)
- No built-in confidence score per ship
- Not the state of the art for detection tasks

**Best for**: Initial prototype, rough ship area estimation, or when you only need a segmentation mask.

---

### Model Comparison Summary

| Model | mAP (SAR) | Inference speed | Small ships | Dense scenes | OBB | Complexity |
|---|---|---|---|---|---|---|
| YOLOv8/11 | High | Very fast | Good | Moderate | Native | Low |
| Faster R-CNN (Rotated) | Very high | Slow | Very good | Good | With MMRotate | Medium |
| RT-DETR | Very high | Fast | Good | Excellent | Partial | Medium |
| ST-YOLO (Swin+YOLO) | Highest | Slow | Excellent | Good | Yes | High |
| U-Net | Moderate | Fast | Poor | Poor | No | Very low |

**Recommendation**: Start with **YOLOv8-OBB** as the baseline. It has the best ecosystem, SAR literature support, and OBB capabilities. Move to **RT-DETR** or **ST-YOLO** if you need higher accuracy in complex scenes.

---

### Existing SAR Ship Detection Datasets for Pretraining / Benchmarking

Before training on your own data, consider pretraining or benchmarking on:

| Dataset | Sensor | Ships | Images | Notes |
|---|---|---|---|---|
| **SSDD** | RS-2, TSX, S-1 | 2,456 | 1,160 | Multi-sensor, 1–15 m res [4] |
| **HRSID** | S-1, TSX, TDX | 16,951 | 5,604 | High-res, instance seg masks [5] |
| **SAR-Ship** | S-1, GF-3 | 59,535 | 43,819 | Large scale, Sentinel-1 dominant |
| **LS-SSDD-v1.0** | S-1 | ~6,000 | 9,000 sub-images | Small ships, AIS-verified labels |
| **xView3-SAR** | S-1 | ~1.4M | Large mosaic | Dark vessels, fishing surveillance [6] |

---

## Part 2: AIS Data as Training Labels

### The Matching Problem

AIS broadcasts ship identity, position (lat/lon), speed (SOG), course (COG), and vessel type every few seconds. A SAR image has a precise acquisition timestamp. To create labels:

1. **Interpolate AIS position** to the exact SAR acquisition time (SAR images are not instantaneous — IW mode takes ~2.7 s to sweep the full scene, so use per-row azimuth time).
2. **Project** the interpolated lat/lon to the image pixel coordinate (using your geocoding grid).
3. **Generate bounding box** from vessel dimensions (AIS transmits vessel length/width).
4. **Verify and filter** — remove AIS messages older than a threshold (e.g., >30 min), vessels in ports, or positions outside the image footprint.

### AIS Interpolation

Use **cubic spline interpolation** over AIS position history:

```python
import numpy as np
from scipy.interpolate import CubicSpline
from datetime import datetime

def interpolate_ais_position(ais_records: list[dict], target_time: datetime) -> tuple[float, float]:
    """
    Interpolate AIS lat/lon to a target timestamp.

    ais_records: list of dicts with keys 'timestamp', 'lat', 'lon'
    target_time: datetime of SAR pixel acquisition
    """
    # Sort by time and convert to seconds since first record
    ais_records = sorted(ais_records, key=lambda r: r['timestamp'])
    t0 = ais_records[0]['timestamp']
    t_sec = np.array([(r['timestamp'] - t0).total_seconds() for r in ais_records])
    lats  = np.array([r['lat'] for r in ais_records])
    lons  = np.array([r['lon'] for r in ais_records])

    t_query = (target_time - t0).total_seconds()

    if len(ais_records) >= 4:
        lat_cs = CubicSpline(t_sec, lats)
        lon_cs = CubicSpline(t_sec, lons)
    else:
        # Fall back to linear if too few points
        lat_cs = lambda t: np.interp(t, t_sec, lats)
        lon_cs = lambda t: np.interp(t, t_sec, lons)

    return float(lat_cs(t_query)), float(lon_cs(t_query))
```

### Generating YOLO OBB Labels

After interpolation and coordinate projection:

```python
def ais_to_yolo_obb_label(
    lat: float, lon: float,
    heading_deg: float,   # COG from AIS
    length_m: float,      # vessel length from AIS
    width_m: float,       # vessel beam from AIS
    lat_grid: np.ndarray, # from your geocoding
    lon_grid: np.ndarray,
    m_per_pixel: float,   # ground sampling distance
    image_height: int,
    image_width: int,
    class_id: int = 0
) -> str | None:
    """
    Returns a YOLO OBB label line: class cx cy w h angle (all normalized 0-1)
    """
    # Find nearest pixel to AIS lat/lon
    dist = np.sqrt((lat_grid - lat)**2 + (lon_grid - lon)**2)
    row, col = np.unravel_index(dist.argmin(), dist.shape)

    # Convert physical size to pixels
    w_px = width_m  / m_per_pixel
    h_px = length_m / m_per_pixel

    # Normalize to image dimensions
    cx = col / image_width
    cy = row / image_height
    w  = w_px / image_width
    h  = h_px / image_height

    # YOLO OBB angle: convert heading to image angle convention
    # Heading 0° = North = up in image, YOLO OBB angle is clockwise from x-axis
    angle = (90 - heading_deg) % 180  # convert to image convention

    if 0 < cx < 1 and 0 < cy < 1:
        return f"{class_id} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f} {angle:.2f}"
    return None
```

### Label Quality Issues and Mitigations

| Issue | Cause | Mitigation |
|---|---|---|
| Positional offset ~100–200 m | SAR Doppler shift of moving targets | Apply Doppler correction using SOG/COG |
| AIS gap / spoofing | Dark vessels intentionally disable AIS | These become **unlabeled negatives** (important!) |
| Wrong vessel dimensions | AIS metadata errors | Filter by plausible size (10–400 m) |
| Dense port scenes | Many ships close together | Increase NMS IoU threshold during labeling |
| Stale AIS data | Vessel moved since last broadcast | Reject AIS records >30 min from SAR acquisition time |

### Dark Vessels = Unlabeled Positives (Critical)

Ships without AIS appear as bright SAR targets with **no label** — if treated as background, the model learns to ignore real ships. Mitigations:
- Run a **traditional CFAR detector** to find all bright targets; flag any CFAR detection without an AIS match as "uncertain" (exclude from training, or send to human review)
- Use the xView3 labeling protocol: CFAR → AIS match → human verification → label [6]

---

## Part 3: Professional MLOps Stack

### Overview

```
Data Ingestion → Labeling → Versioning → Training → Evaluation → Registry → Deployment → Monitoring → Retraining
```

### Tool Stack

| Layer | Tool | Purpose |
|---|---|---|
| Data versioning | **DVC** | Version large GeoTIFF datasets alongside Git |
| Experiment tracking | **MLflow** | Log metrics, params, artifacts per run |
| Label management | **Label Studio** | Human review of uncertain detections |
| Training orchestration | **Hydra** | Config management for hyperparameters |
| Model registry | **MLflow Model Registry** | Staging → Production promotion |
| Serving | **Triton / TorchServe / FastAPI** | Model inference endpoint |
| Monitoring | **Evidently AI** | Data drift, prediction drift detection |
| CI/CD | **GitHub Actions** | Trigger retraining on new data |
| Compute | **SLURM / Ray / SageMaker** | Distributed training |

---

### 3.1 Data Versioning with DVC

```bash
# Initialize DVC in your project
git init && dvc init

# Track your dataset directory
dvc add data/images/ data/labels/
git add data/images.dvc data/labels.dvc .gitignore
git commit -m "dataset v1: 1000 SAR images with AIS labels"

# Push data to remote (S3, GCS, Azure, SSH)
dvc remote add -d myremote s3://my-bucket/sar-ships
dvc push
```

Every `git commit` = a reproducible snapshot of code + data version. `dvc repro` reruns the full pipeline from that state.

---

### 3.2 Experiment Tracking with MLflow

```python
import mlflow
import mlflow.pytorch

mlflow.set_experiment("sar-ship-detection-yolov8")

with mlflow.start_run(run_name="yolov8-obb-v1"):
    # Log hyperparameters
    mlflow.log_params({
        "model": "yolov8m-obb",
        "img_size": 640,
        "epochs": 100,
        "batch_size": 16,
        "lr0": 0.01,
        "dataset_version": "v2.1",   # DVC tag
        "augmentation": "mosaic+flipud",
    })

    # Train
    results = model.train(...)

    # Log metrics per epoch
    for epoch, metrics in enumerate(results):
        mlflow.log_metrics({
            "mAP50": metrics["mAP50"],
            "mAP50-95": metrics["mAP50-95"],
            "precision": metrics["precision"],
            "recall": metrics["recall"],
            "val_loss": metrics["val/box_loss"],
        }, step=epoch)

    # Log model artifact
    mlflow.pytorch.log_model(model, "yolov8-ship-detector")

    # Log confusion matrix, PR curve as artifacts
    mlflow.log_artifact("runs/detect/train/confusion_matrix.png")
    mlflow.log_artifact("runs/detect/train/PR_curve.png")
```

---

### 3.3 Active Learning Loop

Rather than labeling everything upfront, use **active learning** to prioritize which images to label:

```
1. Train model on labeled set L
2. Run inference on large unlabeled pool U
3. Select uncertain samples (low confidence, high entropy)
4. Send to human review (Label Studio)
5. Add reviewed labels → L
6. Retrain → go to step 2
```

Uncertainty sampling strategies:
- **Least confidence**: select predictions where `max(score) < threshold` (e.g., 0.3–0.6)
- **Entropy**: `H = -Σ p_i log(p_i)` over class probabilities — higher = more uncertain
- **Disagreement**: run two models; flag where they disagree

```python
def get_uncertain_chips(model, unlabeled_pool, confidence_threshold=0.4):
    """Return image paths where model is uncertain."""
    uncertain = []
    for path, image in unlabeled_pool:
        results = model.predict(image, verbose=False)
        scores = [box.conf.item() for box in results[0].boxes]
        if not scores:
            continue  # no detection at all — also uncertain
        max_conf = max(scores)
        if max_conf < confidence_threshold:
            uncertain.append((path, max_conf))
    return sorted(uncertain, key=lambda x: x[1])  # lowest confidence first
```

---

### 3.4 Continual Learning: Improving Over Time

As new SAR images arrive with AIS labels, the model should improve without forgetting what it already knows. Key strategies:

**Data flywheel**:
```
New SAR image → Auto-label (AIS match) → Uncertainty filter → Human review if uncertain
→ Append to versioned dataset (DVC) → Trigger retraining → Evaluate → Promote if better
```

**Preventing catastrophic forgetting**:
- **Replay buffer**: always include a random sample of old data in each new training run (e.g., 30% old + 70% new data)
- **Elastic Weight Consolidation (EWC)**: penalise changes to weights that were important for previous tasks
- **Fine-tuning with low LR**: fine-tune on new data with a much smaller learning rate than initial training

**Versioning strategy**:
```
model-v1.0  ← trained on dataset-v1 (1,000 images)
model-v1.1  ← fine-tuned on dataset-v2 (+200 new images) with replay
model-v2.0  ← full retrain on dataset-v5 (5,000 images)
```

---

### 3.5 Model Registry and Promotion

```python
import mlflow
from mlflow import MlflowClient

client = MlflowClient()

# Register a model version from a run
model_uri = f"runs:/{run_id}/yolov8-ship-detector"
mv = mlflow.register_model(model_uri, "sar-ship-detector")

# Transition through stages
client.transition_model_version_stage(
    name="sar-ship-detector",
    version=mv.version,
    stage="Staging"
)

# After evaluation passes:
client.transition_model_version_stage(
    name="sar-ship-detector",
    version=mv.version,
    stage="Production"
)
```

Promotion criteria (automate with GitHub Actions):
- `mAP50 > 0.80` on held-out test set
- `precision > 0.85` (low false alarm rate)
- `recall > 0.80` (catches most ships)
- No regression vs. current production model (mAP drop < 2%)

---

### 3.6 Evaluation Metrics

Standard metrics for ship detection:

| Metric | Formula | Target |
|---|---|---|
| **Precision** | TP / (TP + FP) | > 0.85 (few false alarms) |
| **Recall** | TP / (TP + FN) | > 0.80 (catch most ships) |
| **mAP@50** | Mean AP at IoU=0.50 | > 0.80 |
| **mAP@50-95** | Mean AP at IoU=0.50:0.95 | > 0.60 |
| **F1** | 2·P·R / (P+R) | Optimise threshold here |
| **Miss rate** | FN / (TP + FN) | < 0.20 |

For ship detection specifically, **recall is more important than precision** — a missed ship (dark vessel) is worse than a false alarm that a human analyst can quickly discard.

**Confusion matrix slices** to monitor:
- Performance by ship size (small < 50 m, medium 50–200 m, large > 200 m)
- Performance by sea state (wind speed bins from SAR-derived wind)
- Performance by scene type (open ocean vs. coastal vs. port)

---

### 3.7 Monitoring in Production

```python
# Evidently AI — detect data drift between training distribution and production inputs
from evidently.report import Report
from evidently.metric_preset import DataDriftPreset

report = Report(metrics=[DataDriftPreset()])
report.run(reference_data=train_statistics, current_data=production_statistics)
report.save_html("drift_report.html")
```

Signals to monitor:
- **Input drift**: mean/variance of amplitude values, scene noise floor — alerts if sensor calibration changes or a new Sentinel-1 pass type appears
- **Prediction drift**: distribution of detection scores, number of detections per image — sudden spikes may indicate a geolocation error or unusual sea state
- **Label drift**: as AIS data coverage changes (more/fewer vessels reporting), labeling quality changes

**Retraining trigger**: automate with GitHub Actions:

```yaml
# .github/workflows/retrain.yml
on:
  schedule:
    - cron: '0 2 * * 1'    # every Monday 02:00
  workflow_dispatch:         # or manual trigger

jobs:
  retrain:
    runs-on: gpu-runner
    steps:
      - uses: actions/checkout@v4
      - run: dvc pull          # get latest data
      - run: python train.py   # train + log to MLflow
      - run: python evaluate.py --promote-if-better
```

---

### 3.8 Full Directory Structure

```
sar-ship-detection/
├── data/
│   ├── images/              ← GeoTIFFs (DVC tracked)
│   ├── labels/              ← YOLO OBB .txt files (DVC tracked)
│   ├── ais/                 ← raw AIS records (DVC tracked)
│   └── splits/              ← train.txt, val.txt, test.txt
├── src/
│   ├── data/
│   │   ├── ais_labeler.py   ← AIS interpolation + label generation
│   │   ├── chip_extractor.py ← sliding window chipping of GeoTIFFs
│   │   └── dataset.py       ← PyTorch Dataset class
│   ├── models/
│   │   ├── train.py         ← training entrypoint (MLflow logging)
│   │   ├── evaluate.py      ← mAP, precision, recall computation
│   │   └── infer.py         ← production inference
│   ├── active_learning/
│   │   ├── uncertainty.py   ← uncertainty sampling
│   │   └── label_studio.py  ← Label Studio integration
│   └── monitoring/
│       └── drift.py         ← Evidently drift reports
├── configs/                 ← Hydra YAML configs
│   ├── model/yolov8.yaml
│   └── dataset/sentinel1.yaml
├── dvc.yaml                 ← DVC pipeline definition
├── dvc.lock
├── mlflow/                  ← local MLflow tracking (or remote URI)
├── .github/workflows/       ← CI/CD retraining pipeline
└── requirements.txt
```

---

## Summary Recommendations

1. **Start with YOLOv8-OBB** — best community support, native OBB, one-line train/export. Pretrain on SSDD or SAR-Ship, fine-tune on your AIS-labeled data.
2. **AIS labeling pipeline**: interpolate AIS positions to SAR azimuth time per row, project to pixel coordinates, generate YOLO OBB labels. Flag CFAR detections without AIS match for human review.
3. **Use DVC + MLflow from day one** — even if you only have 500 images. Retroactively adding data versioning is painful.
4. **Active learning loop** — don't label everything. Let the model tell you which images are hardest, send those to human review first.
5. **Track recall over precision** — in maritime surveillance, missing a ship is worse than a false alarm.
6. **Replay buffer in continual learning** — always mix old + new data to prevent forgetting.
7. **Monitor amplitude statistics** — SAR sensors drift; input drift will degrade model performance before you notice in mAP.

---

## References

[1] Comparison among YOLO Series in SAR Ship Detection. ACM ICPR 2024. [https://dl.acm.org/doi/10.1145/3704323.3704358](https://dl.acm.org/doi/10.1145/3704323.3704358)

[2] YOLOSAR-Lite: Lightweight Framework for Real-Time SAR Ship Detection. 2024. [https://www.tandfonline.com/doi/full/10.1080/17538947.2024.2405525](https://www.tandfonline.com/doi/full/10.1080/17538947.2024.2405525)

[3] ST-YOLOA: Swin-Transformer YOLO with Attention for SAR Ship Detection. Frontiers 2023. [https://www.frontiersin.org/journals/neurorobotics/articles/10.3389/fnbot.2023.1170163/full](https://www.frontiersin.org/journals/neurorobotics/articles/10.3389/fnbot.2023.1170163/full)

[4] SSDD Official Release. Remote Sensing 2021. [https://www.mdpi.com/2072-4292/13/18/3690](https://www.mdpi.com/2072-4292/13/18/3690)

[5] HRSID GitHub. [https://github.com/chaozhong2010/HRSID](https://github.com/chaozhong2010/HRSID)

[6] xView3-SAR: Detecting Dark Fishing Activity. NeurIPS 2022. [https://proceedings.neurips.cc/paper_files/paper/2022/file/f4d4a021f9051a6c18183b059117e8b5-Paper-Datasets_and_Benchmarks.pdf](https://proceedings.neurips.cc/paper_files/paper/2022/file/f4d4a021f9051a6c18183b059117e8b5-Paper-Datasets_and_Benchmarks.pdf)

[7] Classification-Aided SAR and AIS Fusion. Remote Sensing 2021. [https://www.mdpi.com/2072-4292/13/1/104](https://www.mdpi.com/2072-4292/13/1/104)

[8] Image and AIS Data Fusion for Maritime CV Applications. arXiv 2023. [https://arxiv.org/html/2312.05270v1](https://arxiv.org/html/2312.05270v1)

[9] End-2-End Active Learning with DVC, MLflow, Label Studio. DagsHub. [https://dagshub.com/blog/build-an-end-2-end-active-learning-pipeline-part-1/](https://dagshub.com/blog/build-an-end-2-end-active-learning-pipeline-part-1/)

[10] Satellite Imagery Datasets Containing Ships. GitHub. [https://github.com/jasonmanesis/Satellite-Imagery-Datasets-Containing-Ships](https://github.com/jasonmanesis/Satellite-Imagery-Datasets-Containing-Ships)
