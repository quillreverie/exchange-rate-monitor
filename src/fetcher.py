from __future__ import annotations
from decimal import Decimal
from time import time
from typing import Protocol
import logging
import requests


class Fetcher(Protocol):
    def fetch(self, quote: str) -> Decimal | None: ...


class ErApiFetcher:
    URL = "https://open.er-api.com/v6/latest/{base}"

    def __init__(self, base: str = "USD", timeout: float = 10.0):
        self._base = base
        self._timeout = timeout
        self._rates_cache: dict[str, Decimal] | None = None
        self._cache_valid_until: float = 0.0  # time_next_update_unix，过期即重拉

    def _load_rates(self) -> dict[str, Decimal] | None:
        # 命中且未过期才复用，避免常驻进程跨刷新点返回昨日汇率
        if self._rates_cache is not None and time() < self._cache_valid_until:
            return self._rates_cache
        try:
            resp = requests.get(
                self.URL.format(base=self._base),
                timeout=self._timeout,
                headers={"User-Agent": "exchange-rate-monitor/0.1"},
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            logging.warning("拉取 %s 汇率失败", self._base, exc_info=True)
            return None
        if not isinstance(data, dict):
            return None
        raw_rates = data.get("rates") or {}
        cache: dict[str, Decimal] = {}
        for k, v in raw_rates.items():
            try:
                d = Decimal(str(v))
            except Exception:
                continue
            if d > 0:
                cache[str(k).upper()] = d
        self._rates_cache = cache
        # 数据源自带的下次刷新时间，用作缓存 TTL；缺失则兜底 1 小时
        try:
            self._cache_valid_until = float(data.get("time_next_update_unix", time() + 3600))
        except (TypeError, ValueError):
            self._cache_valid_until = time() + 3600
        return cache

    def fetch(self, quote: str) -> Decimal | None:
        cache = self._load_rates()
        if cache is None:
            return None
        return cache.get(str(quote).upper())