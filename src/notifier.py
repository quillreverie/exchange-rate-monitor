from __future__ import annotations
from typing import Protocol
import requests


class Notifier(Protocol):
    def send(self, message: str) -> None: ...


class TelegramNotifier:
    API = "https://api.telegram.org/bot{token}/sendMessage"

    def __init__(self, token: str, chat_id: str, timeout: float = 10.0):
        self._token = token
        self._chat_id = chat_id
        self._timeout = timeout

    def send(self, message: str) -> None:
        url = self.API.format(token=self._token)
        resp = requests.post(
            url,
            data={"chat_id": self._chat_id, "text": message},
            timeout=self._timeout,
        )
        resp.raise_for_status()