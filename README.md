# Ship detection

## Development environment (devcontainer)

The recommended way to develop is using the provided devcontainer, which includes Python 3.13, Jupyter, and all dev tooling pre-installed.

**Prerequisites:**
- [Docker](https://www.docker.com/products/docker-desktop)
- [VSCode](https://code.visualstudio.com/) with the [Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)

**Steps:**
1. Open the repository in VSCode
2. When prompted, click **"Reopen in Container"** — or open the Command Palette (`Ctrl+Shift+P` / `Cmd+Shift+P`) and run **"Dev Containers: Reopen in Container"**
3. Wait for the container to build and `pip install -e '.[dev]'` to complete
4. To start Jupyter: open the Command Palette and run **"Jupyter: Create New Jupyter Notebook"**, or launch from the terminal:
   ```sh
   jupyter notebook --ip=0.0.0.0 --no-browser
   ```
   Then open the forwarded port 8888 in your browser.

## Data

The `data/` directory is tracked in git for its folder structure only — actual data files are gitignored.

```
data/
├── raw/
│   ├── sentinel1/    # Downloaded Sentinel-1 scenes (.SAFE / .tif)
│   └── ais/          # AIS vessel position data (.csv)
├── processed/
│   └── north_sea/    # Clipped, reprojected, analysis-ready rasters
└── cache/
    └── index.json    # Download manifest (auto-generated)
```

The cache index (`data/cache/index.json`) is created automatically on first download and tracks which scenes have already been fetched, keyed by scene ID. Before downloading a scene, check the index to avoid re-downloading.

Sentinel-1 scenes are sourced from the [Copernicus Data Space API](https://documentation.dataspace.copernicus.eu/APIs.html).

## Running tests

A Docker-based test environment is provided that runs linting and tests on Python 3.13.

Build and run:

```sh
docker build -f docker/Dockerfile.test -t ship-detection-test .
docker run --rm ship-detection-test
```

This will run:
- `ruff check` — lint checks
- `ruff format --check` — formatting checks
- `pytest` — unit tests with coverage report