from decimal import Decimal
from unittest.mock import patch, MagicMock
from src.fetcher import ErApiFetcher


def test_fetch_returns_rate():
    f = ErApiFetcher()
    fake = {"rates": {"CNY": "6.78"}}
    with patch("src.fetcher.requests.get") as mock_get:
        resp = MagicMock()
        resp.json.return_value = fake
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp
        r = f.fetch("CNY")
        assert r == Decimal("6.78")


def test_fetch_missing_quote_returns_none():
    f = ErApiFetcher()
    with patch("src.fetcher.requests.get") as mock_get:
        resp = MagicMock()
        resp.json.return_value = {"rates": {"JPY": 100}}
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp
        assert f.fetch("CNY") is None


def test_fetch_network_error_returns_none():
    f = ErApiFetcher()
    with patch("src.fetcher.requests.get", side_effect=Exception("boom")):
        assert f.fetch("CNY") is None


def test_fetch_nonpositive_rate_returns_none():
    f = ErApiFetcher()
    with patch("src.fetcher.requests.get") as mock_get:
        resp = MagicMock()
        resp.json.return_value = {"rates": {"CNY": 0}}
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp
        assert f.fetch("CNY") is None


def test_fetch_caches_single_request():
    """多个 quote 共享一次请求（缓存响应）。"""
    f = ErApiFetcher()
    fake = {"rates": {"CNY": "6.78", "KRW": "1380"}}
    with patch("src.fetcher.requests.get") as mock_get:
        resp = MagicMock()
        resp.json.return_value = fake
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp
        assert f.fetch("CNY") == Decimal("6.78")
        assert mock_get.call_count == 1
        # 后续 quote 命中缓存，不再发请求
        assert f.fetch("KRW") == Decimal("1380")
        assert f.fetch("JPY") is None  # 不在 rates
    assert mock_get.call_count == 1


def test_fetch_network_failure_no_cache():
    """网络失败时缓存为 None，每次 fetch 都会重试（不缓存失败）。"""
    f = ErApiFetcher()
    with patch("src.fetcher.requests.get", side_effect=Exception("boom")) as m:
        assert f.fetch("CNY") is None
        assert m.call_count == 1