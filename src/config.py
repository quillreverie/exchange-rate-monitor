from __future__ import annotations
import os
from dataclasses import dataclass


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class PairConfig:
    name: str
    base: str
    quote: str


@dataclass(frozen=True)
class Config:
    pairs: list[PairConfig]
    window_days: int
    threshold_pct: float
    cooldown_days: int
    min_ticks: int
    source_fail_threshold: int
    db_path: str
    log_path: str
    tg_bot_token: str
    tg_chat_id: str


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def load_config(path: str) -> Config:
    import yaml
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    pairs_raw = raw.get("pairs")
    _require(isinstance(pairs_raw, list) and len(pairs_raw) > 0, "pairs 必须是非空列表")

    pairs: list[PairConfig] = []
    for i, p in enumerate(pairs_raw):
        _require(isinstance(p, dict), f"pairs[{i}] 必须是映射")
        name = p.get("name", "")
        base = p.get("base", "")
        quote = p.get("quote", "")
        _require(isinstance(name, str) and "/" in name, f"pairs[{i}].name 必须含 '/'，如 'USD/CNY'")
        _require(base and quote, f"pairs[{i}] base/quote 不能为空")
        _require(base.strip().upper() == "USD",
                 f"pairs[{i}].base 当前数据源仅支持 USD（open.er-api.com 以 USD 为基准）")
        pairs.append(PairConfig(name=name.strip(), base=base.strip().upper(), quote=quote.strip().upper()))

    window_days = int(raw.get("window_days", 7))
    threshold_pct = float(raw.get("threshold_pct", 1.0))
    cooldown_days = int(raw.get("cooldown_days", 7))
    min_ticks = int(raw.get("min_ticks", 5))
    source_fail_threshold = int(raw.get("source_fail_threshold", 3))
    db_path = raw.get("db_path", "data/rates.db")
    log_path = raw.get("log_path", "logs/monitor.log")

    _require(window_days >= 1, "window_days 必须 >= 1")
    _require(threshold_pct > 0, "threshold_pct 必须 > 0")
    _require(cooldown_days >= 0, "cooldown_days 必须 >= 0")
    _require(min_ticks >= 2, "min_ticks 必须 >= 2")
    _require(min_ticks <= window_days + 1,
             f"min_ticks({min_ticks}) 不能超过窗口最大可用天数 window_days+1({window_days + 1})，否则永远数据不足")
    _require(source_fail_threshold >= 1, "source_fail_threshold 必须 >= 1")

    token = os.environ.get("TG_BOT_TOKEN", "")
    chat_id = os.environ.get("TG_CHAT_ID", "")
    _require(token and chat_id, "环境变量 TG_BOT_TOKEN / TG_CHAT_ID 必须设置")

    return Config(
        pairs=pairs,
        window_days=window_days,
        threshold_pct=threshold_pct,
        cooldown_days=cooldown_days,
        min_ticks=min_ticks,
        source_fail_threshold=source_fail_threshold,
        db_path=db_path,
        log_path=log_path,
        tg_bot_token=token,
        tg_chat_id=chat_id,
    )