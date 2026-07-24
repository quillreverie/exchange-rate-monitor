from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal

EPS = Decimal("1e-6")


@dataclass(frozen=True)
class Analysis:
    exceeded: bool
    net_change_pct: float
    direction: str          # "up" | "down" | ""
    earliest: Decimal | None
    latest: Decimal | None
    ready: bool
    reason: str            # "" | "insufficient_data" | "not_exceeded"


def analyze(window: list[tuple[str, Decimal]],
            threshold_pct: float,
            min_ticks: int,
            window_days: int) -> Analysis:
    # window 升序 [(date, rate)]
    clean = [(d, r) for d, r in window if r is not None and r > 0]
    if len(clean) < min_ticks:
        return Analysis(False, 0.0, "", None, None, False, "insufficient_data")

    earliest_date, earliest = clean[0]
    latest_date, latest = clean[-1]
    denom = earliest if earliest > EPS else EPS
    net = (latest - earliest) / denom * Decimal("100")
    net_pct = float(net)
    direction = "up" if net_pct > 0 else ("down" if net_pct < 0 else "")
    exceeded = abs(net_pct) >= threshold_pct
    reason = "" if exceeded else "not_exceeded"
    return Analysis(exceeded, net_pct, direction, earliest, latest, True, reason)