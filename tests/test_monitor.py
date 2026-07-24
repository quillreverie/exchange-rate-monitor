from decimal import Decimal
from unittest.mock import MagicMock
from datetime import datetime, timezone, timedelta
from src.config import Config, PairConfig
from src.monitor import build_app, App, _today_iso


def mkconfig(db=":memory:"):
    return Config(
        pairs=[PairConfig("USD/CNY", "USD", "CNY")],
        window_days=7, threshold_pct=1.0, cooldown_days=7,
        min_ticks=5, source_fail_threshold=3,
        db_path=db, log_path=":none:",
        tg_bot_token="t", tg_chat_id="c",
    )


def test_cold_start_no_alert(tmp_path):
    cfg = mkconfig(str(tmp_path / "c.db"))
    app = build_app(cfg)
    fake = MagicMock()
    fake.fetch.return_value = Decimal("6.80")
    app.fetcher = fake
    app.notifier = MagicMock()
    app.run_once(now_epoch=1_700_000_000)
    app.notifier.send.assert_not_called()  # 数据不足，不告警


def test_alert_on_exceed(tmp_path):
    cfg = mkconfig(str(tmp_path / "a.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.notifier = MagicMock()
    base_ts = 1_700_000_000
    today = datetime.fromtimestamp(base_ts, tz=timezone.utc)
    # 预填 5 天历史首价 6.78
    for i in range(5, 0, -1):
        d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        app.store.record_tick("USD/CNY", d, Decimal("6.78"))
    app.fetcher.fetch.return_value = Decimal("6.88")  # +1.47%
    app.run_once(now_epoch=base_ts)
    app.notifier.send.assert_called_once()
    assert "USD/CNY" in app.notifier.send.call_args[0][0]


def test_pending_replay(tmp_path):
    cfg = mkconfig(str(tmp_path / "p.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = None
    app.notifier = MagicMock()
    seq = app.store.next_seq()
    app.store.enqueue_pending("USD/CNY", "old alert", seq, created_epoch=1_700_000_000)
    app.run_once(now_epoch=1_700_000_000)
    sent = app.notifier.send.call_args_list[0].args[0]
    assert sent.startswith("【补发")
    assert "old alert" in sent
    assert app.store.drain_pending() == []


def test_pending_replay_marks_stale(tmp_path):
    cfg = mkconfig(str(tmp_path / "p2.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = None
    app.notifier = MagicMock()
    seq = app.store.next_seq()
    # 旧告警 created 在 Day0（2023-11-14），当日 run 在 Day1（+86400 → 2023-11-15）
    created = 1_700_000_000
    app.store.enqueue_pending("USD/CNY", "old alert", seq, created_epoch=created)
    app.run_once(now_epoch=created + 86400)
    sent = app.notifier.send.call_args_list[0].args[0]
    assert sent.startswith("【补发")
    assert "2023-11-14" in sent  # 补发日期必须来自 created_epoch，不是运行日
    assert "old alert" in sent


def test_source_fail_selfcheck(tmp_path):
    cfg = mkconfig(str(tmp_path / "s.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = None  # 持续失败
    app.notifier = MagicMock()
    for i in range(3):
        app.run_once(now_epoch=1_700_000_000 + i)
    calls = [c.args[0] for c in app.notifier.send.call_args_list]
    assert any("源失联" in m for m in calls)


def test_no_realert_on_sustained_exceed(tmp_path):
    cfg = mkconfig(str(tmp_path / "r.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.notifier = MagicMock()
    base = 1_700_000_000
    today = datetime.fromtimestamp(base, tz=timezone.utc)
    for i in range(5, 0, -1):
        app.store.record_tick(
            "USD/CNY", (today - timedelta(days=i)).strftime("%Y-%m-%d"), Decimal("6.78")
        )
    app.fetcher.fetch.return_value = Decimal("6.88")  # +1.47% 超阈
    app.run_once(now_epoch=base)            # 第一次推
    # 次日仍超阈（首价不变、今日价仍 6.88）→ 边沿触发不应重推
    next_day = base + 86400
    # 预填次日历史的"首价"不变，确保仍超阈
    app.run_once(now_epoch=next_day)
    assert app.notifier.send.call_count == 1


def test_dry_run_does_not_persist(tmp_path):
    cfg = mkconfig(str(tmp_path / "d.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = Decimal("6.88")
    app.notifier = MagicMock()
    base = 1_700_000_000
    # 先积累历史以满足 min_ticks
    today = datetime.fromtimestamp(base, tz=timezone.utc)
    for i in range(5, 0, -1):
        app.store.record_tick("USD/CNY", (today - timedelta(days=i)).strftime("%Y-%m-%d"),
                               Decimal("6.78"))
    app.run_once(now_epoch=base, dry_run=True)
    # 不推送、不写今日 tick、不写 alert_state
    app.notifier.send.assert_not_called()
    assert app.store.get_window("USD/CNY", today.strftime("%Y-%m-%d"),
                                today.strftime("%Y-%m-%d")) == []
    assert app.store.get_alert_state("USD/CNY") is None


def test_dry_run_does_not_increment_source_fail(tmp_path):
    cfg = mkconfig(str(tmp_path / "sf.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = None
    app.notifier = MagicMock()
    app.run_once(now_epoch=1_700_000_000, dry_run=True)
    # source_fail 不应被计数
    assert app.store.increment_source_fail("USD/CNY") == 1  # 从 0 起计，证明之前没计过


def test_guard_skips_dirty_after_gap(tmp_path):
    """两日空窗口（周末）后，护栏应基于最近一条 date<today 的 tick 放行/拒绝。"""
    cfg = mkconfig(str(tmp_path / "g.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.notifier = MagicMock()
    base = 1_700_000_000
    today = datetime.fromtimestamp(base, tz=timezone.utc)
    # 只在前 3 天有一条 tick（中间两日空）
    app.store.record_tick("USD/CNY", (today - timedelta(days=3)).strftime("%Y-%m-%d"),
                          Decimal("6.80"))
    # 今日源抖动返回脏值 999，相对 6.80 > 20%，应被护栏拒绝
    app.fetcher.fetch.return_value = Decimal("999")
    app.run_once(now_epoch=base)
    app.notifier.send.assert_not_called()
    # 脏 tick 不入库
    assert app.store.get_window("USD/CNY", today.strftime("%Y-%m-%d"),
                                today.strftime("%Y-%m-%d")) == []


def test_guard_passes_without_any_history(tmp_path):
    """冷启动无任何历史时，护栏无基准则放行（保守）。"""
    cfg = mkconfig(str(tmp_path / "g2.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.fetcher.fetch.return_value = Decimal("6.80")
    app.notifier = MagicMock()
    app.run_once(now_epoch=1_700_000_000)
    # 冷启动数据不足不告警，但 tick 应入库
    today = _today_iso(1_700_000_000)
    assert app.store.get_window("USD/CNY", today, today) != []


def test_failed_alert_no_double_push(tmp_path):
    """告警发送失败入 pending 后，下一轮不应既补发又新告警（双推修复）。"""
    cfg = mkconfig(str(tmp_path / "dbl.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.notifier = MagicMock()
    base = 1_700_000_000
    today = datetime.fromtimestamp(base, tz=timezone.utc)
    for i in range(5, 0, -1):
        app.store.record_tick("USD/CNY", (today - timedelta(days=i)).strftime("%Y-%m-%d"),
                             Decimal("6.78"))
    app.fetcher.fetch.return_value = Decimal("6.88")  # +1.47% 超阈

    # Day0：send 抛错 → 入 pending；state 应已推进（was_exceeded=True）
    app.notifier.send.side_effect = Exception("net")
    app.run_once(now_epoch=base)
    assert app.store.drain_pending() != []
    st = app.store.get_alert_state("USD/CNY")
    assert st is not None and st.was_exceeded is True

    # Day1：网络恢复，send 不再抛。开头补发(带【补发】前缀)一条；主循环 decide
    # 因 was_exceeded=True 同方向 → edge_already_alerted 不应再发新告警。
    app.notifier.send.side_effect = None
    app.notifier.send.reset_mock()
    app.fetcher.fetch.return_value = Decimal("6.88")
    app.run_once(now_epoch=base + 86400)
    # 恰好只补发一次，无第二条
    assert app.notifier.send.call_count == 1
    sent = app.notifier.send.call_args_list[0].args[0]
    assert sent.startswith("【补发")
    # pending 清空
    assert app.store.drain_pending() == []


def test_token_sanitized_in_log(tmp_path, caplog):
    """告警发送失败时日志不得包含真实 bot token。"""
    import logging as _logging
    cfg = mkconfig(str(tmp_path / "tok.db"))
    app = build_app(cfg)
    app.fetcher = MagicMock()
    app.notifier = MagicMock()
    app.notifier.send.side_effect = Exception(
        "401 Client Error for url: https://api.telegram.org/bot123456:ABCDEF/sendMessage")
    base = 1_700_000_000
    today = datetime.fromtimestamp(base, tz=timezone.utc)
    for i in range(5, 0, -1):
        app.store.record_tick("USD/CNY", (today - timedelta(days=i)).strftime("%Y-%m-%d"),
                             Decimal("6.78"))
    app.fetcher.fetch.return_value = Decimal("6.88")
    with caplog.at_level(_logging.WARNING):
        app.run_once(now_epoch=base)
    assert "123456:ABCDEF" not in caplog.text
    assert "bot***" in caplog.text