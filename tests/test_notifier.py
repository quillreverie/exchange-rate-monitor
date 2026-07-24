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


def test_send_truncates_long_message():
    n = TelegramNotifier(token="123:abc", chat_id="-1001")
    long_msg = "x" * 5000
    with patch("src.notifier.requests.post") as mock_post:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        mock_post.return_value = resp
        with patch("src.notifier.sleep"):  # 截断路径不触发 429，无需 sleep
            n.send(long_msg)
        sent = mock_post.call_args.kwargs["data"]["text"]
        assert len(sent) == 4000


def test_send_429_retries_then_succeeds():
    n = TelegramNotifier(token="123:abc", chat_id="-1001")
    ok = MagicMock()
    ok.status_code = 200
    ok.raise_for_status.return_value = None
    err = MagicMock()
    err.status_code = 429
    err.json.return_value = {"parameters": {"retry_after": 1}}
    with patch("src.notifier.requests.post", side_effect=[err, ok]) as mock_post, \
         patch("src.notifier.sleep") as sleep_mock:
        n.send("hello")
    assert mock_post.call_count == 2
    sleep_mock.assert_called_once()  # 429 后退避了一次


def test_send_429_twice_finally_raises():
    n = TelegramNotifier(token="123:abc", chat_id="-1001")
    err = MagicMock()
    err.status_code = 429
    err.json.return_value = {"parameters": {"retry_after": 1}}
    err.raise_for_status.side_effect = Exception("429 persisted")
    with patch("src.notifier.requests.post", side_effect=[err, err]) as mock_post, \
         patch("src.notifier.sleep"):
        with pytest.raises(Exception):
            n.send("hello")
    # 只重试一次（attempt 0,1），第二次 429 抛错
    assert mock_post.call_count == 2