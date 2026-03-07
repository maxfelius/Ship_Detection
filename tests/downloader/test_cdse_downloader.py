from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.downloader.CDSE_downloader import BURST_DOWNLOAD_URL, CDSEDownloader


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_response(
    status_code: int,
    content: bytes = b"",
    headers: dict | None = None,
    json_body: dict | None = None,
    text: str = "",
) -> MagicMock:
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.json.return_value = json_body or {}
    resp.text = text
    # iter_content yields the full content as a single chunk
    resp.iter_content = MagicMock(return_value=iter([content] if content else []))
    return resp


BURST_ID = "fc29b7b7-61a7-4a56-910c-2902a89f55b5"
BURST_URL = BURST_DOWNLOAD_URL.format(BURST_ID)


@pytest.fixture
def downloader():
    with patch("src.downloader.CDSE_downloader.Session") as MockSession:
        MockSession.return_value = MagicMock()
        dl = CDSEDownloader(username="user", password="pass")
        yield dl, dl._session


# ---------------------------------------------------------------------------
# process_burst — success paths
# ---------------------------------------------------------------------------


class TestProcessBurstSuccess:
    def test_filename_from_content_disposition(self, downloader, tmp_path):
        dl, mock_session = downloader
        content = b"PK\x03\x04fake-zip-data"
        ok_resp = make_response(
            200,
            content=content,
            headers={"Content-Disposition": "attachment; filename=burst_data.zip"},
        )
        mock_session.post.return_value = ok_resp

        result = dl.process_burst(BURST_ID, tmp_path)

        assert result == tmp_path / "burst_data.zip"
        assert result.read_bytes() == content

    def test_filename_falls_back_to_burst_id(self, downloader, tmp_path):
        dl, mock_session = downloader
        ok_resp = make_response(200, content=b"data", headers={})
        mock_session.post.return_value = ok_resp

        result = dl.process_burst(BURST_ID, tmp_path)

        assert result == tmp_path / f"{BURST_ID}.zip"

    def test_output_dir_created_if_missing(self, downloader, tmp_path):
        dl, mock_session = downloader
        new_dir = tmp_path / "nested" / "output"
        mock_session.post.return_value = make_response(200, content=b"data", headers={})

        dl.process_burst(BURST_ID, new_dir)

        assert new_dir.is_dir()

    def test_correct_url_is_called(self, downloader, tmp_path):
        dl, mock_session = downloader
        mock_session.post.return_value = make_response(200, content=b"x", headers={})

        dl.process_burst(BURST_ID, tmp_path)

        first_call_url = mock_session.post.call_args_list[0][0][0]
        assert first_call_url == BURST_URL

    def test_post_called_with_stream_and_no_redirects(self, downloader, tmp_path):
        dl, mock_session = downloader
        mock_session.post.return_value = make_response(200, content=b"x", headers={})

        dl.process_burst(BURST_ID, tmp_path)

        _, kwargs = mock_session.post.call_args_list[0]
        assert kwargs.get("stream") is True
        assert kwargs.get("allow_redirects") is False


# ---------------------------------------------------------------------------
# process_burst — redirect flow
# ---------------------------------------------------------------------------


class TestProcessBurstRedirect:
    def test_follows_3xx_redirect(self, downloader, tmp_path):
        dl, mock_session = downloader
        redirect_url = "https://zipper.dataspace.copernicus.eu/download/abc"
        redirect_resp = make_response(
            302, headers={"Location": redirect_url}
        )
        ok_resp = make_response(
            200,
            content=b"zip-bytes",
            headers={"Content-Disposition": "attachment; filename=result.zip"},
        )
        mock_session.post.side_effect = [redirect_resp, ok_resp]

        result = dl.process_burst(BURST_ID, tmp_path)

        assert mock_session.post.call_count == 2
        second_call_url = mock_session.post.call_args_list[1][0][0]
        assert second_call_url == redirect_url
        assert result.read_bytes() == b"zip-bytes"

    @pytest.mark.parametrize("status_code", [301, 302, 307, 308])
    def test_all_3xx_codes_trigger_redirect(self, downloader, tmp_path, status_code):
        dl, mock_session = downloader
        redirect_resp = make_response(
            status_code, headers={"Location": "https://example.com/redirected"}
        )
        ok_resp = make_response(200, content=b"data", headers={})
        mock_session.post.side_effect = [redirect_resp, ok_resp]

        dl.process_burst(BURST_ID, tmp_path)

        assert mock_session.post.call_count == 2


# ---------------------------------------------------------------------------
# process_burst — error paths
# ---------------------------------------------------------------------------


class TestProcessBurstErrors:
    def test_raises_on_non_200_with_json_body(self, downloader, tmp_path):
        dl, mock_session = downloader
        err_resp = make_response(
            500,
            headers={"Content-Type": "application/json"},
            json_body={"error": "internal server error"},
        )
        mock_session.post.return_value = err_resp

        with pytest.raises(RuntimeError, match="Failed to process burst"):
            dl.process_burst(BURST_ID, tmp_path)

    def test_raises_on_non_200_with_text_body(self, downloader, tmp_path):
        dl, mock_session = downloader
        err_resp = make_response(
            503,
            headers={"Content-Type": "text/plain"},
            text="Service unavailable",
        )
        mock_session.post.return_value = err_resp

        with pytest.raises(RuntimeError, match="Failed to process burst"):
            dl.process_burst(BURST_ID, tmp_path)

    def test_raises_on_404(self, downloader, tmp_path):
        dl, mock_session = downloader
        mock_session.post.return_value = make_response(404, text="Not found")

        with pytest.raises(RuntimeError):
            dl.process_burst(BURST_ID, tmp_path)
