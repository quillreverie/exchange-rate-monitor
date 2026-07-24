from __future__ import annotations
from time import sleep
from typing import Protocol
import logging
import requests


class Notifier(Protocol):
    def send(self, message: str) -> None: ...


class TelegramNotifier:
    API = "https://api.telegram.org/bot{token}/sendMessage"
    MAX_LEN = 4000  # Telegram 单条上限 4096，留余量

    def __init__(self, token: str, chat_id: str, timeout: float = 10.0):
        self._token = token
        self._chat_id = chat_id
        self._timeout = timeout

    def send(self, message: str) -> None:
        if len(message) > self.MAX_LEN:
            logging.warning("告警消息过长(%d)，截断到 %d", len(message), self.MAX_LEN)
            message = message[:self.MAX_LEN]
        url = self.API.format(token=self._token)
        # 429 限速：读 retry_after 退避后重试一次；仍 429 则抛 HTTPError
        for attempt in (0, 1):
            resp = requests.post(
                url,
                data={"chat_id": self._chat_id, "text": message},
                timeout=self._timeout,
            )
            if resp.status_code == 429:
                if attempt == 1:
                    resp.raise_for_status()  # 重试后仍限速，抛错让上层入 pending
                    return
                try:
                    after = float(resp.json().get("parameters", {}).get("retry_after", 1))
                except (ValueError, TypeError):
                    after = 1.0
                logging.warning("Telegram 429 限速，%ss 后重试一次", after)
                sleep(min(after, 30.0))  # 上限 30s 防卡死
                continue
            resp.raise_for_status()
            return