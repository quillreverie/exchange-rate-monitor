from __future__ import annotations
from dataclasses import dataclass
from src.analyzer import Analysis
from src.store import AlertState

DAY = 86400


@dataclass(frozen=True)
class AlertDecision:
    should_alert: bool
    reason: str   # "" | "same_direction_cooldown" | "edge_already_alerted" | "not_exceeded" | "flip"


def decide(analysis: Analysis, state: AlertState | None,
           now_epoch: int, cooldown_days: int) -> AlertDecision:
    if not analysis.exceeded:
        return AlertDecision(False, "not_exceeded")

    direction = analysis.direction
    if state is None:
        return AlertDecision(True, "")

    if state.was_exceeded and state.last_alert_direction == direction:
        # 仍在超阈同方向，电平已触发过 → 不重推
        return AlertDecision(False, "edge_already_alerted")

    # 方向反转 → 立即打破冷却告警
    if state.last_alert_direction and state.last_alert_direction != direction:
        return AlertDecision(True, "flip")

    # 同方向但上次已回落（was_exceeded=False）：受冷却时窗约束
    cooldown_secs = cooldown_days * DAY
    if now_epoch - state.last_alert_epoch < cooldown_secs:
        return AlertDecision(False, "same_direction_cooldown")

    return AlertDecision(True, "")