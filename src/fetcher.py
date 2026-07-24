from __future__ import annotations
from decimal import Decimal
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
        self._rates_cache: dict[str, Decimal] | None = None  # 单进程内复用一次响应

    def _load_rates(self) -> dict[str, Decimal] | None:
        if self._rates_cache is not None:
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
        raw_rates = (data.get("rates") or {}) if isinstance(data, dict) else {}
        cache: dict[str, Decimal] = {}
        for k, v in raw_rates.items():
            try:
                d = Decimal(str(v))
            except Exception:
                continue
            if d > 0:
                cache[str(k).upper()] = d
        self._rates_cache = cache
        return cache

    def fetch(self, quote: str) -> Decimal | None:
        cache = self._load_rates()
        if cache is None:
            return None
        return cache.get(str(quote).upper())