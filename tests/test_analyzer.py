from decimal import Decimal
from src.analyzer import analyze


def D(x):
    return Decimal(str(x))


def make_window(seq):
    # seq: [(date, rate)]
    return [(d, D(r)) for d, r in seq]


def test_insufficient_ticks():
    win = make_window([("2026-07-20", 6.78)])
    a = analyze(win, threshold_pct=1.0, min_ticks=5, window_days=7)
    assert not a.ready
    assert a.reason == "insufficient_data"
    assert not a.exceeded


def test_not_exceeded():
    win = make_window([
        ("2026-07-18", 6.78), ("2026-07-19", 6.79),
        ("2026-07-20", 6.80), ("2026-07-21", 6.79),
        ("2026-07-22", 6.80), ("2026-07-23", 6.81),
        ("2026-07-24", 6.81),
    ])
    a = analyze(win, threshold_pct=1.0, min_ticks=5, window_days=7)
    assert a.ready
    assert not a.exceeded
    assert a.reason == "not_exceeded"


def test_exceeded_up():
    win = make_window([
        ("2026-07-18", 6.78), ("2026-07-19", 6.80),
        ("2026-07-20", 6.85), ("2026-07-21", 6.86),
        ("2026-07-22", 6.90), ("2026-07-23", 6.88),
        ("2026-07-24", 6.88),
    ])
    # (6.88 - 6.78)/6.78 = 1.47%
    a = analyze(win, threshold_pct=1.0, min_ticks=5, window_days=7)
    assert a.exceeded
    assert a.direction == "up"
    assert round(a.net_change_pct, 2) == 1.47


def test_exceeded_down():
    win = make_window([
        ("2026-07-18", 6.90), ("2026-07-19", 6.88),
        ("2026-07-20", 6.85), ("2026-07-21", 6.82),
        ("2026-07-22", 6.81), ("2026-07-23", 6.80),
        ("2026-07-24", 6.78),
    ])
    a = analyze(win, threshold_pct=1.0, min_ticks=5, window_days=7)
    assert a.exceeded
    assert a.direction == "down"


def test_division_zero_guard():
    win = make_window([
        ("2026-07-20", 0), ("2026-07-21", 0),
        ("2026-07-22", 0), ("2026-07-23", 0),
        ("2026-07-24", 6.80),
    ])
    a = analyze(win, threshold_pct=1.0, min_ticks=5, window_days=7)
    # earliest 脏数据为 0，不应崩溃；exceeded 与否取决于实现，但必须不抛
    assert a.ready or a.reason == "insufficient_data"