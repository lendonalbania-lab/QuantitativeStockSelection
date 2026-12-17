"""向钉钉自定义机器人推送一条 markdown 告警，用于 GitHub Actions 失败通知。

刻意只依赖 Python 标准库：即使项目第三方依赖（requests / pandas 等）安装失败，
失败告警依然能够送达，避免"任务失败但没人收到通知"。

用法::

    python3 scripts/dingtalk_alert.py --title "标题" --text "正文"

环境变量：
    DINGTALK_WEBHOOK_URL  必填，钉钉自定义机器人 Webhook
    DINGTALK_SECRET       可选，加签密钥（形如 SEC...）
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.parse
import urllib.request


def signed_url(webhook_url: str, secret: str | None) -> str:
    """按钉钉加签规则为 Webhook URL 追加 timestamp 和 sign 参数。"""
    if not secret:
        return webhook_url
    timestamp = str(round(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(
        secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest))
    separator = "&" if "?" in webhook_url else "?"
    return f"{webhook_url}{separator}timestamp={timestamp}&sign={sign}"


def push(url: str, secret: str | None, title: str, text: str) -> None:
    """推送 markdown 消息；推送失败时抛异常，由调用方决定如何降级。"""
    payload = {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": f"### {title}\n\n{text}"},
        "at": {"isAtAll": False},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        signed_url(url, secret),
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        if response.status != 200:
            raise OSError(f"HTTP {response.status}")
        body = json.loads(response.read().decode("utf-8", errors="replace"))
    if not isinstance(body, dict) or body.get("errcode") != 0:
        raise ValueError("钉钉返回非零 errcode")


def main() -> int:
    parser = argparse.ArgumentParser(description="推送钉钉告警（零第三方依赖）")
    parser.add_argument("--title", default="Sequoia-X 告警")
    parser.add_argument("--text", default="")
    parser.add_argument("--url", default=os.environ.get("DINGTALK_WEBHOOK_URL", ""))
    parser.add_argument("--secret", default=os.environ.get("DINGTALK_SECRET", ""))
    args = parser.parse_args()

    if not args.url.strip():
        print("::warning::未配置 DINGTALK_WEBHOOK_URL，跳过告警推送")
        return 0

    try:
        push(args.url, args.secret or None, args.title, args.text)
    except Exception as exc:  # noqa: BLE001 - 告警链路必须吞掉所有异常，不能反过来让 job 更难排查
        # 不打印异常详情，避免 Webhook 或签名被写进日志。
        print(f"::warning::钉钉告警推送异常：{type(exc).__name__}")
        return 0
    print("钉钉告警推送成功")
    return 0


if __name__ == "__main__":
    sys.exit(main())
