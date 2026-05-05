import json
import time
from pathlib import Path

import requests


def get_token(
    client_id: str,
    client_secret: str,
    scope: str,
    token_url: str,
    cache_dir: Path,
) -> str:
    """Return a valid bearer token, refreshing from the API only when the cached one has expired."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / "token.json"

    if cache_path.exists():
        cached = json.loads(cache_path.read_text())
        # keep a 60-second buffer before actual expiry
        if cached.get("expires_at", 0) > time.time() + 60:
            return cached["access_token"]

    response = requests.post(
        token_url,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": scope,
            "grant_type": "client_credentials",
        },
    )
    response.raise_for_status()

    token_data = response.json()
    token_data["expires_at"] = time.time() + token_data.get("expires_in", 3600)
    cache_path.write_text(json.dumps(token_data))

    return token_data["access_token"]
