# Downloading AIS Data via API: Providers, Methods, and Python Code

## Overview

AIS (Automatic Identification System) data is broadcast by ships on VHF radio and collected by:
- **Terrestrial receivers** — shore-based antennas, coverage limited to ~40–60 km from coast
- **Satellite AIS (S-AIS)** — receivers on low-Earth orbit satellites, global coverage

For the **North Sea**, terrestrial coverage from Norway, Denmark, UK, Netherlands, Belgium, and Germany is excellent. The Norwegian government makes this data available for free.

---

## Providers at a Glance

| Provider | Coverage | Historical | Bounding box | Cost | Best for |
|---|---|---|---|---|---|
| **BarentsWatch** | Norway + North Sea (terrestrial) | Yes (full history) | Via MMSI track | Free (register) | North Sea research |
| **Kystverket** | Norwegian waters | Yes (downloadable) | Area filter | Free | Bulk download |
| **AISHub** | Global (aggregated) | No (real-time only) | Yes | Free (limited) | Real-time feed |
| **MarineTraffic / Kpler** | Global (terrestrial + satellite) | Yes | Yes | Commercial ($$) | Production, global |
| **Datalastic** | Global | Yes | Yes (lat/lon + radius) | Commercial ($) | Mid-tier API |
| **VesselFinder** | Global | Yes | Yes | Commercial | Alternative to MT |

**Recommendation for North Sea ship detection research**: Start with **BarentsWatch** (free, great coverage) and **Kystverket** (free bulk download). Use MarineTraffic/Datalastic only if you need satellite AIS or global coverage.

---

## Option 1: BarentsWatch (Free, Best for North Sea)

BarentsWatch is a Norwegian government service that provides open AIS data under the [Norwegian License for Open Government Data (NLOD)](https://data.norge.no/nlod/en/2.0). It covers Norwegian coastal waters and most of the North Sea via terrestrial receivers.

**Developer portal**: [https://developer.barentswatch.no](https://developer.barentswatch.no/docs/category/ais/)

### Authentication (OAuth2 Client Credentials)

Register a client at [https://www.barentswatch.no/minside/](https://www.barentswatch.no/minside/) to get a `client_id` and `client_secret`.

```python
import requests

BARENTSWATCH_TOKEN_URL = "https://id.barentswatch.no/connect/token"

def get_barentswatch_token(client_id: str, client_secret: str) -> str:
    """Fetch an OAuth2 bearer token from BarentsWatch."""
    response = requests.post(
        BARENTSWATCH_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
            "scope": "ais",
        },
    )
    response.raise_for_status()
    return response.json()["access_token"]

token = get_barentswatch_token("your_client_id", "your_client_secret")
headers = {"Authorization": f"Bearer {token}"}
```

### Historical Track by MMSI and Date Range

```python
from datetime import datetime, timezone

BASE_URL = "https://historic.ais.barentswatch.no/v1/historic"

def get_vessel_track(
    mmsi: int,
    from_date: datetime,
    to_date: datetime,
    token: str
) -> dict:
    """
    Get historical AIS positions for a single vessel.
    Returns a GeoJSON FeatureCollection.
    """
    url = f"{BASE_URL}/tracks/{mmsi}/{from_date.isoformat()}/{to_date.isoformat()}"
    response = requests.get(url, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()  # GeoJSON FeatureCollection

# Example: vessel positions on the day of a SAR acquisition
from_dt = datetime(2024, 6, 15, 0, 0, 0, tzinfo=timezone.utc)
to_dt   = datetime(2024, 6, 15, 23, 59, 59, tzinfo=timezone.utc)
track   = get_vessel_track(mmsi=123456789, from_date=from_dt, to_date=to_dt, token=token)
```

### All Vessels in the Last 24 Hours

```python
def get_all_vessels_last24h(token: str) -> list[dict]:
    """Get latest position of all vessels tracked in last 24 hours."""
    url = f"{BASE_URL}/trackslast24hours"
    response = requests.get(url, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()
```

### Live AIS Stream (Real-Time)

BarentsWatch also offers a live SSE (Server-Sent Events) stream:

```python
import sseclient  # pip install sseclient-py

def stream_live_ais(token: str, bbox: dict | None = None):
    """
    Stream live AIS positions from BarentsWatch.
    bbox: {"minLon": float, "maxLon": float, "minLat": float, "maxLat": float}
    """
    url = "https://live.ais.barentswatch.no/v1/combined"
    if bbox:
        params = "&".join(f"{k}={v}" for k, v in bbox.items())
        url = f"{url}?{params}"

    with requests.get(url, headers={"Authorization": f"Bearer {token}"}, stream=True) as resp:
        client = sseclient.SSEClient(resp)
        for event in client.events():
            yield event.data  # JSON string with vessel position

# North Sea bounding box
north_sea_bbox = {"minLon": -5, "maxLon": 10, "minLat": 51, "maxLat": 62}
for msg in stream_live_ais(token, bbox=north_sea_bbox):
    print(msg)
```

---

## Option 2: Kystverket (Norwegian Coastal Administration)

Kystverket provides free public AIS data for Norwegian waters.

- **Historical download (browser)**: [https://ais-public.kystverket.no/](https://ais-public.kystverket.no/) — download CSV/JSON for a date range and area
- **REST API docs**: [https://api.kystverket.no/docs](https://api.kystverket.no/docs)
- **Kystdatahuset (searchable)**: [https://kystdatahuset.no/ws/swagger/index.html](https://kystdatahuset.no/ws/swagger/index.html)
- **Real-time TCP stream** (no registration): `153.44.253.27:5631` — raw NMEA sentences

```python
import socket
import pyais  # pip install pyais

def stream_kystverket_ais(host: str = "153.44.253.27", port: int = 5631):
    """
    Connect to Kystverket's public AIS TCP stream and decode messages.
    No registration required.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.connect((host, port))
        buffer = b""
        while True:
            data = sock.recv(4096)
            if not data:
                break
            buffer += data
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                try:
                    msg = pyais.decode(line.decode("ascii").strip())
                    yield msg.asdict()
                except Exception:
                    continue
```

### Query Kystdatahuset REST API

```python
def get_ais_by_area_and_time(
    from_time: str,   # ISO format: "2024-06-15T10:00:00"
    to_time: str,     # ISO format: "2024-06-15T10:30:00"
    min_lat: float, max_lat: float,
    min_lon: float, max_lon: float,
) -> list[dict]:
    """
    Query Kystdatahuset for AIS positions in a bounding box and time window.
    """
    url = "https://kystdatahuset.no/ws/api/ais/positions"
    params = {
        "fromTime": from_time,
        "toTime": to_time,
        "minLat": min_lat,
        "maxLat": max_lat,
        "minLon": min_lon,
        "maxLon": max_lon,
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()

# Example: North Sea, 30-minute window around SAR acquisition
positions = get_ais_by_area_and_time(
    from_time="2024-06-15T10:00:00",
    to_time="2024-06-15T10:30:00",
    min_lat=51.0, max_lat=62.0,
    min_lon=-5.0, max_lon=10.0,
)
```

---

## Option 3: AISHub (Free, Global Real-Time Feed)

[AISHub](https://www.aishub.net) is a free AIS data sharing cooperative. Members contribute their own receiver data and get access to the aggregated global feed. Provides real-time data only (no history).

**Register at**: [https://www.aishub.net/join-us](https://www.aishub.net/join-us)

```python
import requests

AISHUB_URL = "https://data.aishub.net/ws.php"

def get_aishub_positions(
    username: str,
    min_lat: float, max_lat: float,
    min_lon: float, max_lon: float,
    format_: int = 1,   # 1=JSON, 2=XML, 3=CSV
) -> list[dict]:
    """
    Get current vessel positions in a bounding box from AISHub.
    Note: real-time only, no historical data.
    """
    params = {
        "username": username,
        "format": format_,
        "output": "json",
        "compress": 0,
        "latmin": min_lat,
        "latmax": max_lat,
        "lonmin": min_lon,
        "lonmax": max_lon,
    }
    response = requests.get(AISHUB_URL, params=params)
    response.raise_for_status()
    data = response.json()
    # AISHub returns [metadata_dict, [vessel_list]]
    return data[1] if len(data) > 1 else []

vessels = get_aishub_positions(
    username="your_username",
    min_lat=51.0, max_lat=62.0,
    min_lon=-5.0, max_lon=10.0,
)
```

---

## Option 4: MarineTraffic / Kpler (Commercial, Global)

Best for production use, satellite AIS, and global coverage outside Norwegian waters.

**API docs**: [https://servicedocs.marinetraffic.com](https://servicedocs.marinetraffic.com)
**Python client**: `pip install Marine-Traffic-API`

```python
from marinetrafficapi import MarineTrafficApi

api = MarineTrafficApi(api_key="YOUR_API_KEY")

# Vessel positions in a bounding box (requires paid tier)
positions = api.get_vessel_positions_in_a_dynamic_bounding_box(
    minlat=51.0,
    maxlat=62.0,
    minlon=-5.0,
    maxlon=10.0,
    timespan=10       # minutes back from now
)

for vessel in positions:
    print(vessel.mmsi, vessel.lat, vessel.lon, vessel.timestamp)

# Historical track for a single vessel (requires paid tier)
track = api.vessel_historical_track(
    period="daily",
    days=1,
    mmsi=123456789
)
for pos in track:
    print(pos.latitude, pos.longitude, pos.timestamp)
```

**Pricing**: Pay-per-API-call. Historical data and satellite AIS are separate, more expensive tiers. Not suitable for bulk research without budget.

---

## Option 5: Datalastic (Mid-Tier Commercial)

Good balance of price and features. Supports historical queries with lat/lon + radius or bounding box.

**Docs**: [https://datalastic.com/historical-location-ais-data-api/](https://datalastic.com/historical-location-ais-data-api/)

```python
import requests

def get_datalastic_area_history(
    api_key: str,
    lat: float, lon: float,
    radius_km: float,
    from_date: str,   # "2024-06-15"
    to_date: str,
) -> list[dict]:
    """Get historical vessel positions around a lat/lon point."""
    url = "https://api.datalastic.com/api/v0/vessel_history"
    params = {
        "api-key": api_key,
        "latitude": lat,
        "longitude": lon,
        "radius": radius_km,
        "from_date": from_date,
        "to_date": to_date,
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json().get("data", [])
```

---

## Option 6: AISDB (Open-Source Local Database)

[AISDB](https://github.com/AISViz/AISdb) is a Python library for building and querying a local AIS database (PostgreSQL/TimescaleDB or SQLite). You ingest raw NMEA data (from Kystverket TCP stream, downloaded files, etc.) and then query it efficiently by bounding box and time.

**Install**: `pip install aisdb`

```python
import aisdb
from datetime import datetime, timezone

# Ingest raw AIS data from file or stream into local database
with aisdb.DBConn(dbpath="ais_data.db") as db:
    aisdb.decode_msgs(
        filepaths=["raw_ais_2024_06.nmea"],
        dbconn=db,
        source="kystverket",
        verbose=True
    )

# Query by bounding box and time range
start = datetime(2024, 6, 15, 0, 0, tzinfo=timezone.utc)
end   = datetime(2024, 6, 15, 23, 59, tzinfo=timezone.utc)

# Define spatial domain (North Sea bounding box)
domain = aisdb.DomainFromPoints(
    points=[(-5, 51), (10, 62)],   # SW and NE corners
    names=["north_sea"],
    radial_distances=[None, None]
)

with aisdb.DBConn(dbpath="ais_data.db") as db:
    query = aisdb.DBQuery(
        dbconn=db,
        start=start,
        end=end,
        callback=aisdb.database.sqlfcn_callbacks.in_bbox_time_validmmsi,
        xmin=-5.0, xmax=10.0,
        ymin=51.0, ymax=62.0,
    )
    for vessel_track in query.gen_qry():
        print(vessel_track)
```

---

## Decoding Raw NMEA AIS Messages with `pyais`

When receiving raw NMEA from Kystverket or AISHub, use `pyais` to decode:

**Install**: `pip install pyais`

```python
import pyais

# Decode a single NMEA sentence
msg = pyais.decode("!AIVDM,1,1,,B,15M67N0000G?Uf6E4sBE8p4UF0<0,0*73")
parsed = msg.asdict()
print(parsed)
# {'mmsi': '338234631', 'status': <NavigationStatus.UnderWayUsingEngine: 0>,
#  'speed': 0.0, 'lat': 37.808, 'lon': -122.467, 'course': 0.0, ...}

# Decode a file of NMEA sentences
with pyais.FileReaderStream("ais_raw.nmea") as stream:
    for msg in stream:
        try:
            decoded = msg.decode().asdict()
            # Filter for the North Sea bounding box
            if (51 < decoded.get("lat", 0) < 62 and
                -5 < decoded.get("lon", 0) < 10):
                print(decoded["mmsi"], decoded["lat"], decoded["lon"])
        except Exception:
            continue
```

---

## Matching AIS to SAR Acquisition Time

The key step for generating training labels — see also `slc_coregistration.md`. Given a SAR scene's exact acquisition time, fetch AIS positions from a window around that time:

```python
from datetime import datetime, timedelta, timezone
import pandas as pd

def fetch_ais_for_sar_scene(
    sar_datetime: datetime,
    bbox: dict,
    token: str,
    window_minutes: int = 30
) -> pd.DataFrame:
    """
    Fetch all AIS positions in a bounding box within ±window_minutes
    of the SAR acquisition time.

    Returns a DataFrame with columns:
        mmsi, lat, lon, timestamp, sog, cog, ship_length, ship_width
    """
    from_dt = sar_datetime - timedelta(minutes=window_minutes)
    to_dt   = sar_datetime + timedelta(minutes=window_minutes)

    # Use BarentsWatch historic API
    url = "https://historic.ais.barentswatch.no/v1/historic/positions"
    response = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
        params={
            "fromDate": from_dt.isoformat(),
            "toDate":   to_dt.isoformat(),
            "minLat":   bbox["min_lat"],
            "maxLat":   bbox["max_lat"],
            "minLon":   bbox["min_lon"],
            "maxLon":   bbox["max_lon"],
        }
    )
    response.raise_for_status()
    records = response.json()

    df = pd.DataFrame(records)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df

# Example: fetch AIS for a Sentinel-1 pass
sar_time = datetime(2024, 6, 15, 10, 23, 45, tzinfo=timezone.utc)
north_sea = {"min_lat": 51, "max_lat": 62, "min_lon": -5, "max_lon": 10}

ais_df = fetch_ais_for_sar_scene(sar_time, north_sea, token)
print(f"Found {len(ais_df)} AIS positions near SAR acquisition time")
print(ais_df[["mmsi", "lat", "lon", "sog", "cog"]].head())
```

---

## Summary

For North Sea ship detection research, the recommended stack is:

```
BarentsWatch API          ← primary source, free, good North Sea coverage
    └── Historical tracks by MMSI + date range (GeoJSON output)
    └── Live SSE stream with bounding box filter

Kystverket TCP stream     ← real-time NMEA, no registration, decode with pyais
    └── Or bulk download from ais-public.kystverket.no

AISDB                     ← if you want a local queryable database
    └── Ingest Kystverket stream → query by bbox + datetime

MarineTraffic/Datalastic  ← only if you need satellite AIS or non-Norwegian waters
```

### Key Python packages

| Package | Purpose | Install |
|---|---|---|
| `requests` | HTTP calls to all REST APIs | `pip install requests` |
| `pyais` | Decode raw NMEA AIS messages | `pip install pyais` |
| `aisdb` | Local AIS database + spatial queries | `pip install aisdb` |
| `sseclient-py` | Consume BarentsWatch live SSE stream | `pip install sseclient-py` |
| `pandas` | Wrangle AIS DataFrames | `pip install pandas` |
| `Marine-Traffic-API` | MarineTraffic Python client | `pip install Marine-Traffic-API` |

---

## References

[1] BarentsWatch Developer — Getting Started. [https://developer.barentswatch.no/docs/intro/](https://developer.barentswatch.no/docs/intro/)

[2] BarentsWatch Developer — AIS API. [https://developer.barentswatch.no/docs/category/ais/](https://developer.barentswatch.no/docs/category/ais/)

[2] BarentsWatch OpenAPI Specification. [https://www.barentswatch.no/bwapi/openapi/index.html?urls.primaryName=AIS+API](https://www.barentswatch.no/bwapi/openapi/index.html?urls.primaryName=AIS+API)

[3] Kystverket — Access to AIS Data. [https://www.kystverket.no/en/navigation-and-monitoring/ais/access-to-ais-data/](https://www.kystverket.no/en/navigation-and-monitoring/ais/access-to-ais-data/)

[4] Kystverket AIS Public Download. [https://ais-public.kystverket.no/](https://ais-public.kystverket.no/)

[5] Kystdatahuset REST API (Swagger). [https://kystdatahuset.no/ws/swagger/index.html](https://kystdatahuset.no/ws/swagger/index.html)

[6] AISHub — Free AIS Data Exchange. [https://www.aishub.net/](https://www.aishub.net/)

[7] MarineTraffic API Documentation. [https://servicedocs.marinetraffic.com/](https://servicedocs.marinetraffic.com/)

[8] Datalastic Historical AIS API. [https://datalastic.com/historical-location-ais-data-api/](https://datalastic.com/historical-location-ais-data-api/)

[9] AISDB GitHub. [https://github.com/AISViz/AISdb](https://github.com/AISViz/AISdb)

[10] pyais GitHub. [https://github.com/M0r13n/pyais](https://github.com/M0r13n/pyais)

[11] barentswatch-api-examples GitHub. [https://github.com/barentswatch/barentswatch-api-examples](https://github.com/barentswatch/barentswatch-api-examples)
