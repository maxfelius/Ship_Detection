import shutil
from pathlib import Path

from ultralytics import YOLO

BASE_MODEL = "yolov8n.pt"


def ensure_base_model(model_dir: Path, model_name: str = BASE_MODEL) -> Path:
    """
    Return path to the base YOLO weights in model_dir, downloading if absent.
    Ultralytics caches the download; we copy it into our managed model_dir.
    """
    target = model_dir / model_name
    if target.exists():
        return target

    model_dir.mkdir(parents=True, exist_ok=True)
    model = YOLO(model_name)  # downloads to ultralytics cache
    src = Path(model.ckpt_path)
    if src.resolve() != target.resolve():
        shutil.copy2(src, target)
    return target
