from unittest.mock import MagicMock, patch

import pytest

from src.downloader.burst_fetcher import BurstFetcher, _PAGE_SIZE


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_burst(burst_id: str) -> dict:
    return {"Id": burst_id, "Name": f"burst_{burst_id}"}


def make_page(n: int, start: int = 0) -> dict:
    """Return a catalogue page dict with ``n`` burst records."""
    return {"value": [make_burst(str(i)) for i in range(start, start + n)]}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fetcher():
    with patch("src.downloader.burst_fetcher.CDSEDownloader") as MockDownloader:
        instance = MagicMock()
        MockDownloader.return_value = instance
        f = BurstFetcher(username="user", password="pass")
        yield f, instance


# ---------------------------------------------------------------------------
# Instantiation
# ---------------------------------------------------------------------------


class TestInstantiation:
    def test_creates_cdse_downloader_with_credentials(self):
        with patch("src.downloader.burst_fetcher.CDSEDownloader") as MockDownloader:
            BurstFetcher(username="me@example.com", password="secret")
            MockDownloader.assert_called_once_with("me@example.com", "secret")


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------


class TestPagination:
    def test_single_partial_page_returns_all_records(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(5)

        result = f()

        assert len(result) == 5
        mock_dl.query_bursts.assert_called_once()

    def test_empty_result_returns_empty_list(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(0)

        result = f()

        assert result == []
        mock_dl.query_bursts.assert_called_once()

    def test_exactly_full_page_triggers_second_request(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.side_effect = [
            make_page(_PAGE_SIZE, start=0),
            make_page(0),
        ]

        result = f()

        assert len(result) == _PAGE_SIZE
        assert mock_dl.query_bursts.call_count == 2

    def test_two_full_pages_plus_partial_combines_all(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.side_effect = [
            make_page(_PAGE_SIZE, start=0),
            make_page(_PAGE_SIZE, start=_PAGE_SIZE),
            make_page(7, start=_PAGE_SIZE * 2),
        ]

        result = f()

        assert len(result) == _PAGE_SIZE * 2 + 7
        assert mock_dl.query_bursts.call_count == 3

    def test_skip_increments_by_page_size(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.side_effect = [
            make_page(_PAGE_SIZE, start=0),
            make_page(_PAGE_SIZE, start=_PAGE_SIZE),
            make_page(1, start=_PAGE_SIZE * 2),
        ]

        f()

        skip_values = [c.kwargs["skip"] for c in mock_dl.query_bursts.call_args_list]
        assert skip_values == [0, _PAGE_SIZE, _PAGE_SIZE * 2]

    def test_top_is_always_page_size(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(1)

        f()

        assert mock_dl.query_bursts.call_args.kwargs["top"] == _PAGE_SIZE

    def test_count_is_always_true(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(1)

        f()

        assert mock_dl.query_bursts.call_args.kwargs["count"] is True


# ---------------------------------------------------------------------------
# Filter passthrough
# ---------------------------------------------------------------------------


class TestFilterPassthrough:
    def _call_with_all_filters(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(1)

        f(
            burst_id=15804,
            absolute_burst_id=118199090,
            swath="IW2",
            date_start="2024-08-01",
            date_end="2024-08-15",
            parent_product_name="S1A_IW_SLC__1SDV",
            parent_product_type="IW_SLC__1S",
            parent_product_id="some-uuid",
            polarisation="VV",
            operational_mode="IW",
            orbit_direction="DESCENDING",
            platform="A",
            relative_orbit_number=15,
            datatake_id=4321,
            geometry_wkt="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
            order_by="ContentDate/Start",
        )
        return mock_dl.query_bursts.call_args.kwargs

    def test_burst_id_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["burst_id"] == 15804

    def test_absolute_burst_id_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["absolute_burst_id"] == 118199090

    def test_swath_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["swath"] == "IW2"

    def test_date_start_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["date_start"] == "2024-08-01"

    def test_date_end_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["date_end"] == "2024-08-15"

    def test_parent_product_name_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["parent_product_name"] == "S1A_IW_SLC__1SDV"

    def test_parent_product_type_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["parent_product_type"] == "IW_SLC__1S"

    def test_parent_product_id_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["parent_product_id"] == "some-uuid"

    def test_polarisation_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["polarisation"] == "VV"

    def test_operational_mode_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["operational_mode"] == "IW"

    def test_orbit_direction_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["orbit_direction"] == "DESCENDING"

    def test_platform_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["platform"] == "A"

    def test_relative_orbit_number_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["relative_orbit_number"] == 15

    def test_datatake_id_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["datatake_id"] == 4321

    def test_geometry_wkt_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["geometry_wkt"] == "POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"

    def test_order_by_passed(self, fetcher):
        kwargs = self._call_with_all_filters(fetcher)
        assert kwargs["order_by"] == "ContentDate/Start"

    def test_filters_consistent_across_pages(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.side_effect = [
            make_page(_PAGE_SIZE),
            make_page(1),
        ]

        f(burst_id=15804, swath="IW2", polarisation="VV", orbit_direction="DESCENDING")

        for c in mock_dl.query_bursts.call_args_list:
            assert c.kwargs["burst_id"] == 15804
            assert c.kwargs["swath"] == "IW2"
            assert c.kwargs["polarisation"] == "VV"
            assert c.kwargs["orbit_direction"] == "DESCENDING"

    def test_none_filters_passed_as_none(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(0)

        f()

        kwargs = mock_dl.query_bursts.call_args.kwargs
        for key in (
            "burst_id",
            "swath",
            "date_start",
            "date_end",
            "polarisation",
            "orbit_direction",
        ):
            assert kwargs[key] is None


# ---------------------------------------------------------------------------
# Return value
# ---------------------------------------------------------------------------


class TestReturnValue:
    def test_returns_list_of_dicts(self, fetcher):
        f, mock_dl = fetcher
        mock_dl.query_bursts.return_value = make_page(3)

        result = f()

        assert isinstance(result, list)
        assert all(isinstance(b, dict) for b in result)

    def test_records_are_in_order_across_pages(self, fetcher):
        f, mock_dl = fetcher
        page1_records = [make_burst(str(i)) for i in range(_PAGE_SIZE)]
        page2_records = [make_burst("extra")]
        mock_dl.query_bursts.side_effect = [
            {"value": page1_records},
            {"value": page2_records},
        ]

        result = f()

        assert result[:_PAGE_SIZE] == page1_records
        assert result[-1] == page2_records[0]
