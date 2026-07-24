import os
import pytest
from src.config import load_config, Config, PairConfig, ConfigError


def write_cfg(tmp_path, body):
    p = tmp_path / "config.yaml"
    p.write_text(body, encoding="utf-8")
    return str(p)


def test_loads_valid_config(tmp_path, monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TG_CHAT_ID", "-100123")
    path = write_cfg(tmp_path, """
pairs:
  - {name: "USD/CNY", base: "USD", quote: "CNY"}
window_days: 7
threshold_pct: 1.0
cooldown_days: 7
min_ticks: 5
source_fail_threshold: 3
db_path: "data/rates.db"
log_path: "logs/monitor.log"
""")
    cfg = load_config(path)
    assert isinstance(cfg, Config)
    assert cfg.pairs == [PairConfig("USD/CNY", "USD", "CNY")]
    assert cfg.window_days == 7
    assert cfg.tg_bot_token == "123:abc"
    assert cfg.tg_chat_id == "-100123"


def test_missing_token_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TG_CHAT_ID", raising=False)
    path = write_cfg(tmp_path, "pairs: []\nwindow_days: 7\nthreshold_pct: 1.0\n")
    with pytest.raises(ConfigError):
        load_config(path)


def test_bad_threshold_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "x")
    monkeypatch.setenv("TG_CHAT_ID", "y")
    path = write_cfg(tmp_path, "pairs: []\nwindow_days: 7\nthreshold_pct: 0\n")
    with pytest.raises(ConfigError):
        load_config(path)


def test_empty_pairs_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "x")
    monkeypatch.setenv("TG_CHAT_ID", "y")
    path = write_cfg(tmp_path, "pairs: []\nwindow_days: 7\nthreshold_pct: 1.0\n")
    with pytest.raises(ConfigError):
        load_config(path)


def test_pair_name_format(tmp_path, monkeypatch):
    monkeypatch.setenv("TG_BOT_TOKEN", "x")
    monkeypatch.setenv("TG_CHAT_ID", "y")
    path = write_cfg(tmp_path, """
pairs:
  - {name: "USDCNY", base: "USD", quote: "CNY"}
window_days: 7
threshold_pct: 1.0
""")
    with pytest.raises(ConfigError):
        load_config(path)


def test_min_ticks_above_window_cap_raises(tmp_path, monkeypatch):
    """min_ticks > window_days+1 时窗口永远凑不够，应校验报错。"""
    monkeypatch.setenv("TG_BOT_TOKEN", "x")
    monkeypatch.setenv("TG_CHAT_ID", "y")
    path = write_cfg(tmp_path, """
pairs:
  - {name: "USD/CNY", base: "USD", quote: "CNY"}
window_days: 7
threshold_pct: 1.0
min_ticks: 9
""")
    with pytest.raises(ConfigError):
        load_config(path)


def test_non_usd_base_raises(tmp_path, monkeypatch):
    """base 非 USD 应明确报错，避免用户误以为改 base 会生效。"""
    monkeypatch.setenv("TG_BOT_TOKEN", "x")
    monkeypatch.setenv("TG_CHAT_ID", "y")
    path = write_cfg(tmp_path, """
pairs:
  - {name: "EUR/CNY", base: "EUR", quote: "CNY"}
window_days: 7
threshold_pct: 1.0
""")
    with pytest.raises(ConfigError):
        load_config(path)