from unittest.mock import MagicMock, call, patch

import pytest
import requests

from src.downloader.tool_requests import MAX_RETRIES, Session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_response(status_code: int, json_body: dict | None = None, text: str = "") -> MagicMock:
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = json_body or {}
    resp.text = text
    return resp


def make_token_response(token: str = "test-token") -> MagicMock:
    return make_response(200, json_body={"access_token": token})


def make_session(username: str = "user", password: str = "pass") -> Session:
    return Session(username=username, password=password)


# ---------------------------------------------------------------------------
# Token management
# ---------------------------------------------------------------------------


class TestTokenManagement:
    @patch("src.downloader.tool_requests.requests.post")
    def test_token_fetched_lazily_on_first_request(self, mock_post):
        mock_post.return_value = make_token_response("tok-1")
        session = make_session()

        assert session.access_token == ""

        session._session.request = MagicMock(return_value=make_response(200))
        session.get("https://example.com")

        mock_post.assert_called_once()
        assert session.access_token == "tok-1"

    @patch("src.downloader.tool_requests.requests.post")
    def test_token_not_re_fetched_when_already_present(self, mock_post):
        session = make_session()
        session.access_token = "existing-token"
        session._session.headers.update({"Authorization": "Bearer existing-token"})
        session._session.request = MagicMock(return_value=make_response(200))

        session.get("https://example.com")
        session.get("https://example.com")

        mock_post.assert_not_called()

    @patch("src.downloader.tool_requests.requests.post")
    def test_authorization_header_set_after_token_fetch(self, mock_post):
        mock_post.return_value = make_token_response("my-jwt")
        session = make_session()
        session._session.request = MagicMock(return_value=make_response(200))

        session.get("https://example.com")

        assert session._session.headers.get("Authorization") == "Bearer my-jwt"

    @patch("src.downloader.tool_requests.requests.post")
    def test_fetch_token_raises_on_auth_failure(self, mock_post):
        error_resp = make_response(401)
        error_resp.raise_for_status.side_effect = requests.HTTPError("401")
        mock_post.return_value = error_resp

        session = make_session()
        with pytest.raises(requests.HTTPError):
            session._fetch_token()


# ---------------------------------------------------------------------------
# Retry on 401
# ---------------------------------------------------------------------------


class TestRetryOn401:
    @patch("src.downloader.tool_requests.time.sleep")
    @patch("src.downloader.tool_requests.requests.post")
    def test_401_triggers_token_refresh_and_retry(self, mock_post, mock_sleep):
        mock_post.side_effect = [
            make_token_response("initial"),
            make_token_response("refreshed"),
        ]
        session = make_session()

        ok_response = make_response(200)
        session._session.request = MagicMock(
            side_effect=[make_response(401), ok_response]
        )

        result = session.get("https://example.com")

        assert result.status_code == 200
        assert mock_post.call_count == 2  # initial fetch + one refresh
        assert session._session.request.call_count == 2

    @patch("src.downloader.tool_requests.time.sleep")
    @patch("src.downloader.tool_requests.requests.post")
    def test_returns_401_after_max_retries_exhausted(self, mock_post, mock_sleep):
        mock_post.return_value = make_token_response()
        session = make_session()
        session._session.request = MagicMock(return_value=make_response(401))

        result = session.get("https://example.com")

        assert result.status_code == 401
        assert session._session.request.call_count == MAX_RETRIES

    @patch("src.downloader.tool_requests.time.sleep")
    @patch("src.downloader.tool_requests.requests.post")
    def test_backoff_sleep_called_between_retries(self, mock_post, mock_sleep):
        mock_post.return_value = make_token_response()
        session = make_session()
        session._session.request = MagicMock(return_value=make_response(401))

        session.get("https://example.com")

        # sleep is called between attempts, so MAX_RETRIES - 1 times
        assert mock_sleep.call_count == MAX_RETRIES - 1
        mock_sleep.assert_has_calls([call(1), call(2)])

    @patch("src.downloader.tool_requests.requests.post")
    def test_non_401_error_returned_without_retry(self, mock_post):
        mock_post.return_value = make_token_response()
        session = make_session()
        session._session.request = MagicMock(return_value=make_response(500))

        result = session.get("https://example.com")

        assert result.status_code == 500
        assert session._session.request.call_count == 1


# ---------------------------------------------------------------------------
# HTTP method delegation
# ---------------------------------------------------------------------------


class TestHttpMethods:
    def _patched_session(self) -> tuple[Session, MagicMock, MagicMock]:
        with patch("src.downloader.tool_requests.requests.post") as mock_post:
            mock_post.return_value = make_token_response()
            session = make_session()
            session.access_token = "pre-loaded"

        mock_request = MagicMock(return_value=make_response(200))
        session._session.request = mock_request
        return session, mock_request

    @pytest.mark.parametrize(
        "method_name",
        ["get", "post", "put", "patch", "delete", "head", "options"],
    )
    def test_http_method_uses_correct_verb(self, method_name):
        session, mock_request = self._patched_session()

        method = getattr(session, method_name)
        method("https://example.com/resource")

        mock_request.assert_called_once_with(
            method_name.upper(), "https://example.com/resource"
        )

    def test_kwargs_forwarded_to_underlying_request(self):
        session, mock_request = self._patched_session()

        session.get("https://example.com", params={"q": "ships"}, timeout=30)

        mock_request.assert_called_once_with(
            "GET", "https://example.com", params={"q": "ships"}, timeout=30
        )
