"""零依赖失败告警脚本测试。"""

import base64
import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch
from urllib.parse import unquote_plus

from scripts import dingtalk_alert


def test_signed_url_matches_dingtalk_spec(monkeypatch) -> None:
    secret = "SEC-test-secret"
    url = "https://oapi.dingtalk.com/robot/send?access_token=token"
    monkeypatch.setattr(dingtalk_alert.time, "time", lambda: 1700000000.123)

    signed = dingtalk_alert.signed_url(url, secret)
    assert signed.startswith(url + "&timestamp=")

    query = dict(part.split("=", 1) for part in signed.split("?", 1)[1].split("&"))
    assert query["timestamp"] == "1700000000123"
    expected = base64.b64encode(
        hmac.new(
            secret.encode(),
            f"{query['timestamp']}\n{secret}".encode(),
            hashlib.sha256,
        ).digest()
    ).decode()
    assert unquote_plus(query["sign"]) == expected


def test_signed_url_unchanged_without_secret() -> None:
    url = "https://example.invalid/hook"
    assert dingtalk_alert.signed_url(url, None) == url
    assert dingtalk_alert.signed_url(url, "") == url


def test_push_sends_markdown_and_checks_errcode() -> None:
    resp = MagicMock()
    resp.status = 200
    resp.read.return_value = json.dumps({"errcode": 0}).encode()
    cm = MagicMock()
    cm.__enter__.return_value = resp
    cm.__exit__.return_value = False

    with patch.object(dingtalk_alert.urllib.request, "urlopen", return_value=cm) as urlopen:
        dingtalk_alert.push("https://example.invalid/hook", None, "标题", "正文")

    request = urlopen.call_args.args[0]
    body = json.loads(request.data.decode("utf-8"))
    assert body["msgtype"] == "markdown"
    assert body["markdown"]["title"] == "标题"
    assert "正文" in body["markdown"]["text"]


def test_push_raises_on_nonzero_errcode() -> None:
    resp = MagicMock()
    resp.status = 200
    resp.read.return_value = b'{"errcode": 310000, "errmsg": "bad"}'
    cm = MagicMock()
    cm.__enter__.return_value = resp
    cm.__exit__.return_value = False
    with patch.object(dingtalk_alert.urllib.request, "urlopen", return_value=cm):
        try:
            dingtalk_alert.push("https://example.invalid/hook", None, "t", "x")
        except ValueError:
            pass
        else:
            raise AssertionError("nonzero errcode should raise")


def test_main_skips_when_url_missing(monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.argv", ["dingtalk_alert", "--title", "t", "--text", "x"])
    monkeypatch.delenv("DINGTALK_WEBHOOK_URL", raising=False)
    assert dingtalk_alert.main() == 0
    assert "跳过告警推送" in capsys.readouterr().out


def test_main_swallows_push_failure(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        "sys.argv",
        ["dingtalk_alert", "--url", "https://example.invalid/hook", "--text", "x"],
    )
    with patch.object(dingtalk_alert, "push", side_effect=OSError("network")):
        assert dingtalk_alert.main() == 0
    assert "推送异常" in capsys.readouterr().out
