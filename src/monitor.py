from __future__ import annotations
import logging
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from src.config import Config
from src.fetcher import Fetcher, ErApiFetcher
from src.store import Store, AlertState
from src.analyzer import analyze
from src.alerting import decide
from src.notifier import Notifier, TelegramNotifier


# Telegram 异常 message 里常含 "bot<TOKEN>/sendMessage"，记日志前脱敏
_TOKEN_RE = re.compile(r"bot\d+:[^/\s]+")


def _sanitize_exc(e: Exception) -> str:
    return _TOKEN_RE.sub("bot***", str(e))


def _today_iso(now_epoch: int) -> str:
    return datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m-%d")


def _iso_days_ago(now_epoch: int, days: int) -> str:
    dt = datetime.fromtimestamp(now_epoch, tz=timezone.utc) - timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


class App:
    def __init__(self, config: Config, fetcher: Fetcher, store: Store, notifier: Notifier):
        self.config = config
        self.fetcher = fetcher
        self.store = store
        self.notifier = notifier

    def _send(self, message: str, created_epoch: int | None = None) -> None:
        seq = self.store.next_seq()
        if created_epoch is None:
            created_epoch = int(datetime.now(tz=timezone.utc).timestamp())
        try:
            self.notifier.send(message)
        except Exception:
            self.store.enqueue_pending("", message, seq, created_epoch=created_epoch)
            raise

    def _replay_pending(self) -> None:
        for seq, pair, message, created_epoch in self.store.drain_pending():
            try:
                # 陈旧告警补发时打【补发】前缀，避免与当日新告警混淆
                if created_epoch:
                    mark = "【补发 " + datetime.fromtimestamp(
                        created_epoch, tz=timezone.utc).strftime("%Y-%m-%d") + "】\n"
                else:
                    mark = ""
                self.notifier.send(mark + message)
                self.store.clear_pending(seq)
            except Exception as e:
                # 仅记异常类型与消息，避免 traceback 里的 URL 泄露 Telegram bot token
                logging.warning("补发 pending(seq=%s) 失败：%s，下次重试",
                                seq, _sanitize_exc(e))
                break  # 网络仍不通，下次再试

    def _format_alert(self, pair_name: str, analysis, window_days: int, threshold: float) -> str:
        arrow = "上涨 ↑" if analysis.direction == "up" else "下跌 ↓"
        earliest = float(analysis.earliest) if analysis.earliest is not None else 0.0
        latest = float(analysis.latest) if analysis.latest is not None else 0.0
        return (
            f"💱 {pair_name} {window_days}日净涨跌告警\n"
            f"方向: {arrow}\n"
            f"幅度: {analysis.net_change_pct:+.2f}%（{window_days}日，{earliest:.4g} → {latest:.4g}）\n"
            f"阈值: {threshold}%  窗口: {window_days}天\n"
            f"*基于每日参考价偏离，非可成交盘中价波动"
        )

    def run_once(self, now_epoch: int | None = None, dry_run: bool = False) -> None:
        if now_epoch is None:
            now_epoch = int(datetime.now(tz=timezone.utc).timestamp())
        if not dry_run:
            self._replay_pending()

        for pair in self.config.pairs:
            rate = self.fetcher.fetch(pair.quote)
            if rate is None:
                if dry_run:
                    logging.info("[dry-run] %s 拉取失败（不计 source_fail）", pair.name)
                    continue
                fails = self.store.increment_source_fail(pair.name)
                if fails == self.config.source_fail_threshold:
                    try:
                        self._send(f"⚠️ {pair.name} 源失联：连续 {fails} 次拉取失败，请检查。")
                    except Exception as e:
                        logging.warning("源失联自检告警发送失败：%s", _sanitize_exc(e))
                continue
            if not dry_run:
                self.store.reset_source_fail(pair.name)

            # 量级与跳变护栏：相对"上一 tick（严格早于今日）"跳变 > 20% 视为脏数据。
            # 注意基线锚定到 date<today，不在同日重跑中二次校验当日首条。
            prev = self.store.get_last_tick_before(pair.name, _today_iso(now_epoch))
            if prev is not None:
                prev_rate = float(prev[1])
                if prev_rate > 0 and abs(float(rate) - prev_rate) / prev_rate > 0.20:
                    logging.warning("%s rate 合理性校验失败: prev=%s new=%s，跳过入库",
                                    pair.name, prev_rate, rate)
                    continue

            today = _today_iso(now_epoch)
            if dry_run:
                # 只读：不写库、不写状态，仅计算并打印决策
                start = _iso_days_ago(now_epoch, self.config.window_days)
                window = self.store.get_window(pair.name, start, today)
                analysis = analyze(window, self.config.threshold_pct,
                                   self.config.min_ticks, self.config.window_days)
                state = self.store.get_alert_state(pair.name)
                decision = decide(analysis, state, now_epoch, self.config.cooldown_days)
                logging.info("[dry-run] %s rate=%s analysis=%s decision=%s",
                             pair.name, rate, analysis.reason, decision.reason)
                continue

            self.store.record_tick(pair.name, today, rate)

            start = _iso_days_ago(now_epoch, self.config.window_days)
            window = self.store.get_window(pair.name, start, today)
            analysis = analyze(window, self.config.threshold_pct,
                               self.config.min_ticks, self.config.window_days)

            state = self.store.get_alert_state(pair.name)
            decision = decide(analysis, state, now_epoch, self.config.cooldown_days)

            new_was_exceeded = analysis.ready and analysis.exceeded
            if decision.should_alert:
                msg = self._format_alert(pair.name, analysis,
                                         self.config.window_days, self.config.threshold_pct)
                try:
                    self._send(msg)
                except Exception as e:
                    # 发送失败：消息已入 pending_alerts 补发兜底；
                    # state 仍按"已告警/已超阈"前进，使下次 decide 判 edge_already_alerted 不重推，
                    # 避免下轮补发(带【补发】前缀)+新告警 双推。
                    logging.warning("%s 告警发送失败(已入 pending)：%s", pair.name, _sanitize_exc(e))
                # 无论 send 成败，state 都推进为已告警（pending 保证不丢报）
                self.store.set_alert_state(pair.name, AlertState(
                    last_alert_epoch=now_epoch,
                    last_alert_direction=analysis.direction,
                    was_exceeded=True,
                ))
                self.store.reset_source_fail(pair.name)
            else:
                self.store.set_alert_state(pair.name, AlertState(
                    last_alert_epoch=state.last_alert_epoch if state else 0,
                    last_alert_direction=state.last_alert_direction if state else "",
                    was_exceeded=new_was_exceeded,
                ))


def build_app(config: Config) -> App:
    fetcher = ErApiFetcher(base="USD")
    store = Store(config.db_path)
    notifier = TelegramNotifier(token=config.tg_bot_token, chat_id=config.tg_chat_id)
    return App(config=config, fetcher=fetcher, store=store, notifier=notifier)