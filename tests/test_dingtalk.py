"""钉钉通知属性测试。"""

import base64
import hashlib
import hmac
import json
import logging
from unittest.mock import MagicMock, patch
from urllib.parse import unquote_plus

import pytest
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from sequoia_x.core.config import Settings
from sequoia_x.data.providers.base import Instrument
from sequoia_x.notify.dingtalk import SYMBOLS_PER_MESSAGE, DingTalkNotifier


def make_settings(webhook_url: str = "https://example.com/default", **kwargs) -> Settings:
    return Settings(
        data_provider="baostock",
        db_path="data/test.db",
        start_date="2024-01-01",
        dingtalk_webhook_url=webhook_url,
        **kwargs,
    )


@pytest.fixture
def without_stock_name_lookup():
    with patch.object(DingTalkNotifier, "_get_stock_names", return_value={}):
        yield


@pytest.fixture
def ok_response():
    with patch("requests.post") as post:
        post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"errcode": 0}))
        yield post


@pytest.mark.parametrize(
    ("login_error_code", "expected_codes", "expected_first_name"),
    [
        ("0", "sh603991,sh688551", "金螳螂"),
        ("10002007", "sz002081,sh603991,sh688551", "金 螳 螂"),
    ],
)
def test_markdown_fills_missing_stock_names(
    login_error_code: str, expected_codes: str, expected_first_name: str
) -> None:
    baostock_name = MagicMock(error_code="0")
    baostock_name.next.side_effect = [True, False]
    baostock_name.get_row_data.return_value = [
        "sz.002081", "金螳螂", "2006-11-20", "", "1", "1"
    ]
    no_name = MagicMock(error_code="0")
    no_name.next.return_value = False
    first_result = baostock_name if login_error_code == "0" else no_name
    quotes = (
        'var hq_str_sz002081="金 螳 螂,4.36,4.48";\n'
        'var hq_str_sh603991="领先股份,32.30,32.00";\n'
        'var hq_str_sh688551="科威尔,40.10,39.88";\n'
    ).encode("gb18030")
    notifier = DingTalkNotifier(make_settings())

    with (
        patch("baostock.login", return_value=MagicMock(error_code=login_error_code)),
        patch("baostock.query_stock_basic", side_effect=[first_result, no_name, no_name]),
        patch("baostock.logout"),
        patch("requests.get", return_value=MagicMock(content=quotes)) as get_quotes,
    ):
        messages = notifier._build_markdown(["002081", "603991", "688551"], "UptrendLimitDownStrategy")

    text = messages[0][1]
    assert f"[{expected_first_name}](https://xueqiu.com/S/SZ002081)" in text
    assert "[领先股份](https://xueqiu.com/S/SH603991)" in text
    assert "[科威尔](https://xueqiu.com/S/SH688551)" in text
    assert get_quotes.call_args.args[0] == f"https://hq.sinajs.cn/list={expected_codes}"


def test_markdown_shows_active_provider_and_uses_its_instrument_metadata() -> None:
    from datetime import date

    engine = MagicMock(source="tickflow", trade_date=date(2026, 12, 7))
    engine.get_instrument.return_value = Instrument("920002", "BJ", "万达轴承")
    notifier = DingTalkNotifier(make_settings(), engine=engine)

    with patch("baostock.login") as login, patch("requests.get") as fetch:
        messages = notifier._build_markdown(["920002"], "TurtleTradeStrategy")

    text = messages[0][1]
    assert "**日期：** 2026-12-07" in text
    assert "**行情源：** tickflow" in text
    assert "[万达轴承](https://xueqiu.com/S/BJ920002)" in text
    login.assert_not_called()
    fetch.assert_not_called()


def test_markdown_marks_empty_selection() -> None:
    with patch.object(DingTalkNotifier, "_get_stock_names", return_value={}):
        messages = DingTalkNotifier(make_settings())._build_markdown([], "MaVolumeStrategy")

    assert len(messages) == 1
    assert "无选股结果" in messages[0][1]
    assert "**选股数量：** 0" in messages[0][1]


def test_long_selection_is_split_into_several_messages() -> None:
    symbols = [f"{index:06d}" for index in range(SYMBOLS_PER_MESSAGE * 2 + 1)]
    with patch.object(DingTalkNotifier, "_get_stock_names", return_value={}):
        messages = DingTalkNotifier(make_settings())._build_markdown(symbols, "TurtleTradeStrategy")

    assert len(messages) == 3
    joined = "\n".join(text for _, text in messages)
    for symbol in symbols:
        assert symbol in joined
    assert "（1/3）" in messages[0][0]
    assert "（3/3）" in messages[2][0]


def test_signed_url_appends_timestamp_and_signature() -> None:
    secret = "SEC-test-secret"
    url = "https://oapi.dingtalk.com/robot/send?access_token=token"
    signed = DingTalkNotifier.signed_url(url, secret)
    assert signed.startswith(url + "&timestamp=")
    assert "&sign=" in signed

    query = dict(part.split("=", 1) for part in signed.split("?", 1)[1].split("&"))
    timestamp = query["timestamp"]
    expected = base64.b64encode(
        hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}\n{secret}".encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
    ).decode()
    assert unquote_plus(query["sign"]) == expected


def test_signed_url_is_unchanged_without_secret() -> None:
    url = "https://oapi.dingtalk.com/robot/send?access_token=token"
    assert DingTalkNotifier.signed_url(url, None) == url
    assert DingTalkNotifier.signed_url(url, "") == url


def test_strategy_secret_routing_and_fallback() -> None:
    settings = make_settings(
        dingtalk_secret="global-secret",
        strategy_webhooks={"turtle": "https://example.com/turtle"},
        strategy_secrets={"turtle": "turtle-secret"},
    )
    assert settings.get_webhook_url("turtle") == "https://example.com/turtle"
    assert settings.get_webhook_url("rps") == "https://example.com/default"
    assert settings.get_webhook_secret("turtle") == "turtle-secret"
    assert settings.get_webhook_secret("rps") == "global-secret"


# Feature: sequoia-x-v2, Property 10: 钉钉通知包含所有选股结果
@pytest.mark.usefixtures("without_stock_name_lookup")
@given(
    symbols=st.lists(
        st.text(min_size=6, max_size=6, alphabet="0123456789"),
        min_size=1, max_size=10, unique=True,
    )
)
@h_settings(max_examples=50)
def test_notification_contains_all_symbols(symbols: list[str]) -> None:
    """属性 10：send() 发出的消息体应包含所有 symbol。"""
    notifier = DingTalkNotifier(make_settings())

    with patch("requests.post") as mock_post:
        mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"errcode": 0}))
        assert notifier.send(symbols=symbols, strategy_name="TestStrategy") is True

    bodies = [json.loads(call.kwargs["data"].decode("utf-8")) for call in mock_post.call_args_list]
    combined = json.dumps(bodies, ensure_ascii=False)
    for symbol in symbols:
        assert symbol in combined
    for body in bodies:
        assert body["msgtype"] == "markdown"
        assert body["markdown"]["title"]
        assert "Sequoia-X" in body["markdown"]["text"]


# Feature: sequoia-x-v2, Property 11: 钉钉通知使用配置中的 Webhook URL
@pytest.mark.usefixtures("without_stock_name_lookup")
@given(
    webhook_url=st.from_regex(
        r"https://oapi\.dingtalk\.com/robot/send\?access_token=[a-f0-9]{32}", fullmatch=True
    )
)
@h_settings(max_examples=50)
def test_notification_uses_config_url(webhook_url: str) -> None:
    """属性 11：send() 的请求目标 URL 应等于配置的 Webhook URL（无加签时不变）。"""
    notifier = DingTalkNotifier(make_settings(webhook_url=webhook_url))

    with patch("requests.post") as mock_post:
        mock_post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"errcode": 0}))
        notifier.send(symbols=["000001"], strategy_name="Test", webhook_key="default")

    called_url = mock_post.call_args.args[0]
    assert called_url == webhook_url


# Feature: sequoia-x-v2, Property 12: HTTP 失败时记录 ERROR 日志
@pytest.mark.usefixtures("without_stock_name_lookup")
@given(status_code=st.integers(min_value=400, max_value=599))
@h_settings(max_examples=50)
def test_http_failure_logs_error(status_code: int) -> None:
    """属性 12：非 200 响应时，send() 应记录 ERROR 级别日志并返回 False。"""
    import sequoia_x.notify.dingtalk as dingtalk_module

    notifier = DingTalkNotifier(make_settings())

    dingtalk_logger = logging.getLogger(dingtalk_module.__name__)
    log_records: list[logging.LogRecord] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(record)

    handler = _ListHandler(logging.ERROR)
    dingtalk_logger.addHandler(handler)
    try:
        with patch("requests.post") as mock_post:
            mock_post.return_value = MagicMock(
                status_code=status_code, json=MagicMock(return_value={"errcode": 310000})
            )
            assert notifier.send(symbols=["000001"], strategy_name="Test") is False
    finally:
        dingtalk_logger.removeHandler(handler)

    assert any(record.levelno == logging.ERROR for record in log_records)


def test_request_failure_does_not_raise(without_stock_name_lookup) -> None:
    import requests

    notifier = DingTalkNotifier(make_settings())
    with patch("requests.post", side_effect=requests.RequestException("boom")):
        assert notifier.send(symbols=["000001"], strategy_name="Test") is False


def test_send_uses_utf8_encoded_body(ok_response, without_stock_name_lookup) -> None:
    notifier = DingTalkNotifier(make_settings(dingtalk_secret="secret"))
    assert notifier.send(symbols=["000001"], strategy_name="Test") is True

    url = ok_response.call_args.args[0]
    assert "timestamp=" in url and "sign=" in url
    assert ok_response.call_args.kwargs["headers"]["Content-Type"].startswith("application/json")