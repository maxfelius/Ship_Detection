# Ship Detection — image_detection runtime image
#
# Build (from image_detection/ directory):
#   docker build -f docker/Dockerfile -t ship-detection .
#
# Run a make target (e.g. detect):
#   docker run --rm \
#     -v $(pwd)/data:/app/data \
#     --env-file .env \
#     ship-detection make detect
#
# Override for CUDA training (remove --index-url on the torch RUN line below).

FROM python:3.13-slim

# ── System packages ────────────────────────────────────────────────────────────
# libgomp1   – OpenMP runtime for numpy/scipy parallel ops
# libglib2.0 – GLib, needed by rasterio/GDAL internals
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgomp1 \
        libglib2.0-0t64 \
        make \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── Python packages ────────────────────────────────────────────────────────────
# Install in three explicit layers so Docker cache is useful and the
# opencv/libGL conflict is avoided entirely:
#
#   Layer 1: Everything except ultralytics — establishes opencv-python-headless
#            before ultralytics can pull in opencv-python (which needs libGL).
#   Layer 2: PyTorch — installed separately because it is large and slow;
#            cached independently of other deps.
#   Layer 3: ultralytics --no-deps — prevents pip from replacing
#            opencv-python-headless with the libGL-dependent opencv-python.

# Layer 1: core deps + headless OpenCV
RUN pip install --no-cache-dir \
        "numpy>=1.23.0" \
        "scipy>=1.4.1" \
        "pandas>=1.3" \
        "matplotlib>=3.3.0" \
        "Pillow>=7.1.2" \
        "requests>=2.23.0" \
        "pyyaml>=5.3.1" \
        "python-dotenv" \
        "tqdm>=4.64.0" \
        "psutil" \
        "py-cpuinfo" \
        "rasterio>=1.3" \
        "geopandas>=0.14" \
        "opencv-python-headless>=4.6.0"

# Layer 2: PyTorch
# On x86_64 we request the CPU-only index (avoids a ~2 GB CUDA download).
# On ARM64 PyPI serves the correct platform wheel automatically.
ARG TARGETARCH
RUN if [ "$TARGETARCH" = "amd64" ]; then \
        pip install --no-cache-dir torch torchvision \
            --index-url https://download.pytorch.org/whl/cpu; \
    else \
        pip install --no-cache-dir torch torchvision; \
    fi

# Layer 3: ultralytics without deps + its remaining helper package
RUN pip install --no-cache-dir --no-deps ultralytics \
    && pip install --no-cache-dir "ultralytics-thop>=2.0.0"

# ── Source code ────────────────────────────────────────────────────────────────
COPY . .

# data/ is mounted at runtime, not baked in:
#   docker run -v $(pwd)/data:/app/data ...
VOLUME ["/app/data"]

CMD ["python", "main.py"]
