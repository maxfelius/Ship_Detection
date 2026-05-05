.DEFAULT_GOAL := detect

# Configurable variables — override on the command line:
#   make infer
#   make infer MODEL=data/model/runs/train/weights/last.pt CONF=0.3
MODEL ?= data/model/runs/train/weights/best.pt
CONF  ?= 0.25

DOCKER_IMAGE ?= ship-detection

# ── CV2 detection pipeline ─────────────────────────────────────────────────────

detect:
	python main.py detect

ais:
	python main.py ais

match:
	python main.py match

# Full CV2 pipeline: per image — detect → fetch AIS → match (skips already-processed images)
all:
	python main.py all

# ── YOLO pipeline ──────────────────────────────────────────────────────────────

# Download base weights + fine-tune on data/detected_ships/
train:
	python main.py train

# Run trained model on all images in data/inferred/raw/, enrich with AIS, save to data/inferred/processed/
infer:
	python main.py infer --model "$(MODEL)" --conf $(CONF)

# ── Docker ─────────────────────────────────────────────────────────────────────

# Build the image (run from image_detection/ directory)
docker-build:
	docker build -f docker/Dockerfile -t $(DOCKER_IMAGE) .

# Run any make target inside the container, e.g.:
#   make docker-run TARGET=detect
#   make docker-run TARGET="infer IMAGE=/app/data/image/scene.tiff"
docker-run:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make $(TARGET)

docker-detect:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make detect

docker-ais:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make ais

docker-match:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make match

docker-train:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make train

docker-infer:
	docker run --rm \
		-v "$(PWD)/data:/app/data" \
		--env-file .env \
		$(DOCKER_IMAGE) make infer \
		MODEL="/app/$(MODEL)" CONF=$(CONF)

# ── Housekeeping ───────────────────────────────────────────────────────────────

clean:
	rm -rf data/cv2detections data/ais data/detected_ships data/model/dataset data/model/runs
