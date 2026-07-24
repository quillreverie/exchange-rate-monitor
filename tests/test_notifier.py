from unittest.mock import patch, MagicMock
import pytest
from src.notifier import TelegramNotifier


def test_send_success():
    n = TelegramNotifier(token="123:abc", chat_id="-1001")
    with patch("src.notifier.requests.post") as mock_post:
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        mock_post.return_value = resp
        n.send("hello")
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert "sendMessage" in args[0]
        assert kwargs["data"]["chat_id"] == "-1001"
        assert kwargs["data"]["text"] == "hello"


def test_send_failure_raises():
    n = TelegramNotifier(token="123:abc", chat_id="-1001")
    with patch("src.notifier.requests.post", side_effect=Exception("net")):
        with pytest.raises(Exception):
            n.send("hello")