from decimal import Decimal
from src.store import Store, AlertState


def D(x):
    return Decimal(str(x))


def test_record_and_window(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    s.record_tick("USD/CNY", "2026-07-20", D(6.78))
    s.record_tick("USD/CNY", "2026-07-21", D(6.80))
    # 同日重写幂等
    s.record_tick("USD/CNY", "2026-07-21", D(6.80))
    win = s.get_window("USD/CNY", "2026-07-20", "2026-07-21")
    assert len(win) == 2
    assert win[0] == ("2026-07-20", D(6.78))


def test_window_isolates_pairs(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    s.record_tick("USD/CNY", "2026-07-20", D(6.78))
    s.record_tick("USD/KRW", "2026-07-20", D(1380))
    assert len(s.get_window("USD/CNY", "2026-07-20", "2026-07-20")) == 1
    assert len(s.get_window("USD/KRW", "2026-07-20", "2026-07-20")) == 1


def test_alert_state_roundtrip(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    assert s.get_alert_state("USD/CNY") is None
    st = AlertState(last_alert_epoch=100, last_alert_direction="up", was_exceeded=True)
    s.set_alert_state("USD/CNY", st)
    got = s.get_alert_state("USD/CNY")
    assert got == st


def test_source_fail_counter(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    assert s.increment_source_fail("USD/CNY") == 1
    assert s.increment_source_fail("USD/CNY") == 2
    s.reset_source_fail("USD/CNY")
    assert s.increment_source_fail("USD/CNY") == 1


def test_pending_queue(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    seq1 = s.next_seq()
    seq2 = s.next_seq()
    assert seq2 == seq1 + 1
    s.enqueue_pending("USD/CNY", "msg1", seq1, created_epoch=1000)
    pending = s.drain_pending()
    assert pending == [(seq1, "USD/CNY", "msg1", 1000)]
    s.clear_pending(seq1)
    assert s.drain_pending() == []


def test_get_last_tick_before(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    s.record_tick("USD/CNY", "2026-07-20", D(6.78))
    s.record_tick("USD/CNY", "2026-07-22", D(6.80))
    # 取早于某日且最近的一条
    assert s.get_last_tick_before("USD/CNY", "2026-07-21") == ("2026-07-20", D("6.78"))
    assert s.get_last_tick_before("USD/CNY", "2026-07-23") == ("2026-07-22", D("6.80"))
    # 无更早的 tick
    assert s.get_last_tick_before("USD/CNY", "2026-07-20") is None