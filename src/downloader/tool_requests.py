import logging
import time
import requests
from requests import Response
from typing import Any

logger = logging.getLogger(__name__)

CDSE_TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/auth/realms/CDSE"
    "/protocol/openid-connect/token"
)
MAX_RETRIES = 3
RETRY_BACKOFF = 1  # seconds between retries


class Session:
    """
    A requests-compatible session with automatic OAuth2 token management for CDSE.

    - Lazily fetches an access token on the first request.
    - On HTTP 401, refreshes the token and retries up to MAX_RETRIES times.
    - Exposes get, post, put, patch, delete, head, options mirroring requests.Session.
    """

    def __init__(self, username: str | None = None, password: str | None = None) -> None:
        self.username = username
        self.password = password
        self.access_token: str = ""
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Token management
    # ------------------------------------------------------------------

    def _fetch_token(self) -> None:
        """Obtain a new access token from the CDSE identity provider."""
        logger.debug("Fetching access token for user %s", self.username)
        response = requests.post(
            CDSE_TOKEN_URL,
            data={
                "grant_type": "password",
                "username": self.username,
                "password": self.password,
                "client_id": "cdse-public",
            },
        )
        response.raise_for_status()
        self.access_token = response.json()["access_token"]
        self._session.headers.update({"Authorization": f"Bearer {self.access_token}"})
        logger.debug("Access token acquired")

    def _ensure_token(self) -> None:
        """Fetch a token only when credentials are provided and one is not already held."""
        if self.username and self.password and not self.access_token:
            self._fetch_token()

    # ------------------------------------------------------------------
    # Core request dispatcher with retry-on-401 logic
    # ------------------------------------------------------------------

    def request(self, method: str, url: str, **kwargs: Any) -> Response:
        """
        Send an HTTP request, retrying up to MAX_RETRIES times on 401.

        Each 401 triggers a token refresh before the next attempt.
        """
        self._ensure_token()

        logger.debug("%s %s", method, url)

        last_response: Response | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            response = self._session.request(method, url, **kwargs)
            logger.debug("Response: %s", response.status_code)

            if response.status_code != 401:
                return response

            last_response = response
            if attempt < MAX_RETRIES:
                logger.warning(
                    "401 Unauthorized on attempt %d/%d — refreshing token and retrying",
                    attempt,
                    MAX_RETRIES,
                )
                time.sleep(RETRY_BACKOFF * attempt)
                self._fetch_token()

        logger.error("All %d attempts exhausted with 401 for %s %s", MAX_RETRIES, method, url)
        return last_response  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Public HTTP methods (mirror requests.Session interface)
    # ------------------------------------------------------------------

    def get(self, url: str, **kwargs: Any) -> Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> Response:
        return self.request("DELETE", url, **kwargs)

    def head(self, url: str, **kwargs: Any) -> Response:
        return self.request("HEAD", url, **kwargs)

    def options(self, url: str, **kwargs: Any) -> Response:
        return self.request("OPTIONS", url, **kwargs)
