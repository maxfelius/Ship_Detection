.DEFAULT_GOAL := detect

# Run blob detection on the GeoTIFF in data/image/
detect:
	python main.py

# Fetch AIS tracks from Barentswatch for the time window in data/ais_config.yaml
ais:
	python fetch_ais.py

# Match detected blobs to AIS tracks → data/detected_ships/
match:
	python match_ships.py

# Full pipeline: detect → ais → match
all: detect ais match

clean:
	rm -rf data/cv2detections data/ais data/detected_ships
