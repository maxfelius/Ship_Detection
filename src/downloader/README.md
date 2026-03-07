# Downloader

Utilities for authenticated downloading from the [Copernicus Data Space Ecosystem (CDSE)](https://dataspace.copernicus.eu/).

## Modules

| Module | Purpose |
|---|---|
| `tool_requests.py` | `Session` — a `requests`-compatible HTTP session with automatic OAuth2 token management |
| `CDSE_downloader.py` | `CDSEDownloader` — high-level client for downloading Sentinel-1 burst products |
| `burst_fetcher.py` | `BurstFetcher` — callable that fetches all matching bursts with automatic pagination |

---

## `Session`

A drop-in replacement for `requests.Session` that:

- Lazily fetches a CDSE OAuth2 access token on the first request.
- Automatically refreshes the token and retries up to **3 times** on HTTP 401 responses.
- Exposes the same interface as `requests`: `get`, `post`, `put`, `patch`, `delete`, `head`, `options`.

### Basic usage

```python
from src.downloader.tool_requests import Session

session = Session(username="you@example.com", password="your-password")

# Token is fetched automatically — no manual login step needed
response = session.get("https://download.dataspace.copernicus.eu/some/path")
response.raise_for_status()
data = response.json()
```

### Downloading a file

```python
import shutil
from src.downloader.tool_requests import Session

session = Session(username="you@example.com", password="your-password")

url = (
    "https://download.dataspace.copernicus.eu/odata/v1/Products"
    "('<product-id>')/$value"
)

with session.get(url, stream=True) as resp:
    resp.raise_for_status()
    with open("product.zip", "wb") as f:
        shutil.copyfileobj(resp.raw, f)
```

### Querying the CDSE OData catalogue

```python
from src.downloader.tool_requests import Session

session = Session(username="you@example.com", password="your-password")

params = {
    "$filter": (
        "Collection/Name eq 'SENTINEL-1' "
        "and OData.CSC.Intersects(area=geography'SRID=4326;POINT(12.5 41.9)') "
        "and ContentDate/Start gt 2024-01-01T00:00:00.000Z"
    ),
    "$top": 5,
    "$orderby": "ContentDate/Start desc",
}

resp = session.get(
    "https://catalogue.dataspace.copernicus.eu/odata/v1/Products",
    params=params,
)
resp.raise_for_status()

for product in resp.json()["value"]:
    print(product["Name"], product["Id"])
```

### Using credentials from environment variables

Avoid hard-coding credentials by reading them from the environment:

```python
import os
from src.downloader.tool_requests import Session

session = Session(
    username=os.environ["CDSE_USERNAME"],
    password=os.environ["CDSE_PASSWORD"],
)
```

Or with a `.env` file and `python-dotenv`:

```python
from dotenv import load_dotenv
import os
from src.downloader.tool_requests import Session

load_dotenv()
session = Session(username=os.environ["CDSE_USERNAME"], password=os.environ["CDSE_PASSWORD"])
```

### Manual token access

The current access token is always available on the session object:

```python
print(session.access_token)   # JWT string, empty until first request
```

---

## `CDSEDownloader`

A high-level client for querying the Sentinel-1 SLC Bursts catalogue and downloading burst products via the CDSE processing-on-demand service. Internally uses `Session` for authenticated requests with automatic token refresh.

```python
from src.downloader import CDSEDownloader

downloader = CDSEDownloader(username="you@example.com", password="your-password")
```

---

### `query_bursts(**filters)`

Search the [Bursts catalogue](https://catalogue.dataspace.copernicus.eu/odata/v1/Bursts) with any combination of filters. Returns the raw parsed JSON response.

#### Filter parameters

| Parameter | Type | OData field | Example |
|---|---|---|---|
| `date_start` | `str \| datetime` | `ContentDate/Start gt` | `"2024-08-01T00:00:00.000Z"` |
| `date_end` | `str \| datetime` | `ContentDate/Start lt` | `"2024-09-01T00:00:00.000Z"` |
| `burst_id` | `int` | `BurstId` | `15804` |
| `absolute_burst_id` | `int` | `AbsoluteBurstId` | `118199090` |
| `parent_product_name` | `str` | `ParentProductName` | `"S1A_IW_SLC__..."` |
| `parent_product_type` | `str` | `ParentProductType` | `"IW_SLC__1S"`, `"EW_SLC__1S"` |
| `parent_product_id` | `str` | `ParentProductId` | UUID string |
| `polarisation` | `str` | `PolarisationChannels` | `"VV"`, `"VH"`, `"HH"` |
| `operational_mode` | `str` | `OperationalMode` | `"IW"`, `"EW"` |
| `swath` | `str` | `SwathIdentifier` | `"IW1"`, `"IW2"`, `"IW3"` |
| `orbit_direction` | `str` | `OrbitDirection` | `"ASCENDING"`, `"DESCENDING"` |
| `platform` | `str` | `PlatformSerialIdentifier` | `"A"`, `"B"` |
| `relative_orbit_number` | `int` | `RelativeOrbitNumber` | `15` |
| `datatake_id` | `int` | `DatatakeID` | `4321` |
| `geometry_wkt` | `str` | `OData.CSC.Intersects` | `"POLYGON((lon lat, ...))"` |

#### Pagination / ordering parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `top` | `int` | `20` | Max results to return (max 1000) |
| `skip` | `int` | `0` | Results to skip for pagination (max 10000) |
| `order_by` | `str` | `None` | OData orderby, e.g. `"ContentDate/Start desc"` |
| `count` | `bool` | `False` | Include total match count in response |

#### Examples

```python
# Filter by date range, swath, and polarisation
results = downloader.query_bursts(
    date_start="2024-08-01T00:00:00.000Z",
    date_end="2024-09-01T00:00:00.000Z",
    swath="IW2",
    polarisation="VV",
    order_by="ContentDate/Start desc",
    top=10,
)
for burst in results["value"]:
    print(burst["Id"], burst["Name"])
```

```python
from datetime import datetime

# Spatial filter with a bounding polygon
results = downloader.query_bursts(
    date_start=datetime(2024, 8, 1),
    operational_mode="IW",
    orbit_direction="ASCENDING",
    geometry_wkt="POLYGON((12.0 41.5, 13.0 41.5, 13.0 42.5, 12.0 42.5, 12.0 41.5))",
)
```

```python
# Paginate through all results
page, page_size = 0, 100
while True:
    results = downloader.query_bursts(top=page_size, skip=page * page_size)
    bursts = results["value"]
    if not bursts:
        break
    # process bursts ...
    page += 1
```

---

### `get_burst_metadata(burst_uuid)`

Fetch metadata for a single burst by its UUID. Returns the parsed JSON object.

```python
meta = downloader.get_burst_metadata("fc29b7b7-61a7-4a56-910c-2902a89f55b5")
print(meta["Name"], meta["ContentDate"])
```

---

### `process_burst(burst_uuid, output_dir)`

Download a single burst via the processing-on-demand endpoint. Returns the `Path` of the saved zip file.

| Parameter | Type | Description |
|---|---|---|
| `burst_uuid` | `str` | `Id` UUID from the catalogue |
| `output_dir` | `str \| Path` | Directory to save the zip (created if absent) |

The method handles the full redirect flow automatically:
1. POSTs to the burst endpoint to trigger on-demand processing.
2. Follows any `3xx` redirect to retrieve the processed product.
3. Streams the zip file to disk in 8 KB chunks.

```python
path = downloader.process_burst(
    burst_uuid="fc29b7b7-61a7-4a56-910c-2902a89f55b5",
    output_dir="data/raw/sentinel1",
)
print("Saved to:", path)
```

---

### Full workflow example

```python
import os
from dotenv import load_dotenv
from src.downloader import CDSEDownloader

load_dotenv()

downloader = CDSEDownloader(
    username=os.environ["CDSE_USERNAME"],
    password=os.environ["CDSE_PASSWORD"],
)

# 1. Find bursts over an area of interest
results = downloader.query_bursts(
    date_start="2024-08-01T00:00:00.000Z",
    date_end="2024-09-01T00:00:00.000Z",
    operational_mode="IW",
    swath="IW2",
    polarisation="VV",
    orbit_direction="ASCENDING",
    geometry_wkt="POLYGON((12.0 41.5, 13.0 41.5, 13.0 42.5, 12.0 42.5, 12.0 41.5))",
    order_by="ContentDate/Start desc",
    top=5,
)

# 2. Download the most recent burst
burst_uuid = results["value"][0]["Id"]
path = downloader.process_burst(burst_uuid, output_dir="data/raw/sentinel1")
print("Downloaded:", path)
```

---

## `BurstFetcher`

A callable wrapper around `CDSEDownloader` that fetches **all** matching bursts from the catalogue, handling pagination automatically. Useful when you expect more results than a single page (max 1000 per request) or simply want a single list without managing `skip`/`top` manually.

```python
from src.downloader import BurstFetcher

fetcher = BurstFetcher(username="you@example.com", password="your-password")
```

### Calling the fetcher

Call the instance directly with any combination of filter keyword arguments. It returns a `list[dict]` of all matching burst records.

#### Filter parameters

| Parameter | Type | OData field | Example |
|---|---|---|---|
| `burst_id` | `int` | `BurstId` | `15804` |
| `absolute_burst_id` | `int` | `AbsoluteBurstId` | `118199090` |
| `swath` | `str` | `SwathIdentifier` | `"IW1"`, `"IW2"`, `"IW3"` |
| `date_start` | `str \| datetime` | `ContentDate/Start gt` | `"2024-08-01T00:00:00.000Z"` |
| `date_end` | `str \| datetime` | `ContentDate/Start lt` | `"2024-08-15T00:00:00.000Z"` |
| `parent_product_name` | `str` | `ParentProductName` | `"S1A_IW_SLC__..."` |
| `parent_product_type` | `str` | `ParentProductType` | `"IW_SLC__1S"` |
| `parent_product_id` | `str` | `ParentProductId` | UUID string |
| `polarisation` | `str` | `PolarisationChannels` | `"VV"`, `"VH"`, `"HH"` |
| `operational_mode` | `str` | `OperationalMode` | `"IW"`, `"EW"` |
| `orbit_direction` | `str` | `OrbitDirection` | `"ASCENDING"`, `"DESCENDING"` |
| `platform` | `str` | `PlatformSerialIdentifier` | `"A"`, `"B"` |
| `relative_orbit_number` | `int` | `RelativeOrbitNumber` | `15` |
| `datatake_id` | `int` | `DatatakeID` | `4321` |
| `geometry_wkt` | `str` | `OData.CSC.Intersects` | `"POLYGON((lon lat, ...))"` |
| `order_by` | `str` | `$orderby` | `"ContentDate/Start"` |

### Example — replicating the sample URL

```python
import os
from dotenv import load_dotenv
from src.downloader import BurstFetcher

load_dotenv()

fetcher = BurstFetcher(
    username=os.environ["CDSE_USERNAME"],
    password=os.environ["CDSE_PASSWORD"],
)

bursts = fetcher(
    burst_id=15804,
    swath="IW2",
    date_start="2024-08-01",
    date_end="2024-08-15",
    parent_product_type="IW_SLC__1S",
    polarisation="VV",
    orbit_direction="DESCENDING",
    order_by="ContentDate/Start",
)

print(f"Found {len(bursts)} bursts")
for burst in bursts:
    print(burst["Id"], burst["Name"])
```

### Example — download all fetched bursts

```python
downloader = fetcher._downloader  # reuse the authenticated session

for burst in bursts:
    path = downloader.process_burst(burst["Id"], output_dir="data/raw/sentinel1")
    print("Saved:", path)
```

---

## Authentication details

CDSE uses Keycloak-based OAuth2 (password grant). The token endpoint is:

```
https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token
```

Tokens are short-lived. The `Session` class handles renewal transparently — you do not need to manage token expiry manually.

---

## Requirements

- `requests`

Register a free account at <https://dataspace.copernicus.eu/> to obtain credentials.
