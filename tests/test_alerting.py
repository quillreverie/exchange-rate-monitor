from src.alerting import decide, AlertDecision
from src.analyzer import Analysis
from src.store import AlertState


def mkA(exceeded, direction):
    return Analysis(exceeded=exceeded, net_change_pct=1.5 if exceeded else 0.5,
                    direction=direction, earliest=None, latest=None,
                    ready=True, reason="")


def test_first_exceed_alerts():
    a = mkA(True, "up")
    d = decide(a, None, now_epoch=1000, cooldown_days=7)
    assert d.should_alert


def test_edge_already_alerted_no_realert():
    state = AlertState(last_alert_epoch=1000, last_alert_direction="up", was_exceeded=True)
    a = mkA(True, "up")
    d = decide(a, state, now_epoch=1000 + 100, cooldown_days=7)
    assert not d.should_alert
    assert d.reason == "edge_already_alerted"


def test_same_direction_cooldown():
    # 之前告警过、状态已回落为非超阈
    state = AlertState(last_alert_epoch=1000, last_alert_direction="up", was_exceeded=False)
    a = mkA(True, "up")
    # 仍在冷却内
    d = decide(a, state, now_epoch=1000 + 10 * 86400 - 1, cooldown_days=10)
    assert not d.should_alert
    assert d.reason == "same_direction_cooldown"


def test_cooldown_expired_realert():
    state = AlertState(last_alert_epoch=1000, last_alert_direction="up", was_exceeded=False)
    a = mkA(True, "up")
    d = decide(a, state, now_epoch=1000 + 10 * 86400 + 1, cooldown_days=10)
    assert d.should_alert


def test_flip_direction_alerts():
    # 同方向冷却内，但方向反转 → 立即告警
    state = AlertState(last_alert_epoch=1000, last_alert_direction="up", was_exceeded=False)
    a = mkA(True, "down")
    d = decide(a, state, now_epoch=1000 + 10, cooldown_days=10)
    assert d.should_alert
    assert d.reason == "flip"


def test_not_exceeded_no_alert():
    a = mkA(False, "")
    d = decide(a, None, now_epoch=1000, cooldown_days=7)
    assert not d.should_alert
    assert d.reason == "not_exceeded"