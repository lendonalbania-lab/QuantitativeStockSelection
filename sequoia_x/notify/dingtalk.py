"""钉钉通知模块：将选股结果通过自定义机器人 Webhook 推送至钉钉群。

支持钉钉机器人的两种安全设置：
- 自定义关键词：无需额外配置，Webhook URL 直接可用。
- 加签（推荐）：在 Settings 中配置 DINGTALK_SECRET，本模块自动追加
  timestamp 与 sign 参数。

消息体使用 markdown 类型，长列表会自动分段发送，避免单条消息超限。
"""

import base64
import hashlib
import hmac
import json
import time
from urllib.parse import quote_plus

import requests

from sequoia_x.core.config import Settings
from sequoia_x.core.logger import get_logger
from sequoia_x.data.engine import DataEngine, shanghai_today
from sequoia_x.data.providers.baostock import baostock_session

logger = get_logger(__name__)

# 钉钉自定义机器人 markdown 正文上限为 20000 字符，这里留出安全余量。
MAX_MARKDOWN_CHARS = 18000
# 单条消息内的股票数量上限，超过则分段推送。
SYMBOLS_PER_MESSAGE = 60


class DingTalkNotifier:
    """钉钉自定义机器人推送器。

    根据策略的 webhook_key 路由到对应的钉钉机器人；若该 key 未配置专属
    Webhook，则回退到 Settings.dingtalk_webhook_url。加签密钥同理，按
    webhook_key 查找专属密钥，找不到则回退到全局 DINGTALK_SECRET。
    """

    def __init__(
        self,
        settings: Settings,
        *,
        engine: DataEngine | None = None,
        show_market_source: bool = True,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.show_market_source = show_market_source

    # ------------------------------------------------------------------ 代码与名称

    def _to_xueqiu_code(self, code: str) -> str:
        if self.engine is not None:
            instrument = self.engine.get_instrument(code)
            if instrument is not None:
                return f"{instrument.exchange}{code}"
        if code.startswith("6"):
            return f"SH{code}"
        if code.startswith(("4", "8", "920")):
            return f"BJ{code}"
        return f"SZ{code}"

    @staticmethod
    def _get_baostock_names(symbols: list[str]) -> dict[str, str]:
        names: dict[str, str] = {}
        try:
            with baostock_session() as bs:
                for code in symbols:
                    prefix = "sh" if code.startswith(("6", "9")) else "sz"
                    result = bs.query_stock_basic(code=f"{prefix}.{code}")
                    if result.error_code == "0" and result.next():
                        name = result.get_row_data()[1].strip()
                        if name:
                            names[code] = name
        except Exception as exc:
            logger.warning("BaoStock 查询股票名称出现异常：%s", exc)
        return names

    def _get_stock_names(self, symbols: list[str]) -> dict[str, str]:
        if not symbols:
            return {}

        names: dict[str, str] = {}
        if self.engine is not None:
            for symbol in symbols:
                instrument = self.engine.get_instrument(symbol)
                if instrument is not None and instrument.name:
                    names[symbol] = instrument.name
        elif self.settings.data_provider == "baostock" and self.show_market_source:
            names = self._get_baostock_names(symbols)
        missing = {self._to_xueqiu_code(code).lower(): code for code in symbols if code not in names}
        if not missing:
            return names

        logger.info("缺少 %d 只股票的名称，改查新浪行情", len(missing))
        quote_codes = list(missing)
        batch_size = 100
        for start in range(0, len(quote_codes), batch_size):
            batch = ",".join(quote_codes[start : start + batch_size])
            try:
                response = requests.get(
                    f"https://hq.sinajs.cn/list={batch}",
                    headers={"Referer": "https://finance.sina.com.cn/"},
                    timeout=5,
                )
                response.raise_for_status()
            except requests.RequestException as exc:
                logger.warning("新浪行情查询失败，缺少名称的股票将显示代码：%s", exc)
                break

            for line in response.content.decode("gb18030", errors="replace").splitlines():
                key, _, quote = line.strip().partition('="')
                code = missing.get(key.removeprefix("var hq_str_"))
                name, comma, _ = quote.partition(",")
                if code is not None and comma and name.strip():
                    names[code] = name.strip()
        return names

    # ------------------------------------------------------------------ 消息构建

    def _title(self, strategy_name: str) -> str:
        return f"📈 Sequoia-X 选股播报 | {strategy_name}"

    def _header_lines(self, strategy_name: str, total: int, part: str = "") -> list[str]:
        today = shanghai_today()
        lines = [f"### {self._title(strategy_name)}{part}", ""]
        meta = [f"- **日期：** {today}"]
        if self.engine is not None and self.show_market_source:
            if self.engine.trade_date is not None:
                meta[0] = f"- **日期：** {self.engine.trade_date}"
            meta.append(f"- **行情源：** {self.engine.source}")
        meta.append(f"- **策略：** {strategy_name}")
        meta.append(f"- **选股数量：** {total}")
        lines.extend(meta)
        lines.append("")
        lines.append("---")
        lines.append("")
        return lines

    def _symbol_lines(self, symbols: list[str], names: dict[str, str]) -> list[str]:
        lines: list[str] = []
        for index, code in enumerate(symbols, start=1):
            xq_code = self._to_xueqiu_code(code)
            name = names.get(code, xq_code)
            lines.append(f"{index}. [{name}](https://xueqiu.com/S/{xq_code}) `{xq_code}`")
        return lines

    def _build_markdown(self, symbols: list[str], strategy_name: str) -> list[tuple[str, str]]:
        """构建一条或多条 markdown 消息，返回 [(title, text), ...]。"""
        names = self._get_stock_names(symbols)
        if not symbols:
            lines = self._header_lines(strategy_name, 0)
            lines.append("（无选股结果）")
            return [(self._title(strategy_name), "\n".join(lines))]

        # 按 UTF-8 字节数分段；不能通过截掉列表来满足长度限制。
        header = "\n".join(self._header_lines(strategy_name, len(symbols)))
        budget = MAX_MARKDOWN_CHARS - len(header.encode("utf-8")) - 128
        if budget < 1:
            raise ValueError("消息标题过长")
        groups: list[list[str]] = [[]]
        used = 0
        for line in self._symbol_lines(symbols, names):
            size = len(line.encode("utf-8")) + 1
            if size > budget:
                raise ValueError("单条股票记录过长，无法完整推送")
            if groups[-1] and (used + size > budget or len(groups[-1]) >= SYMBOLS_PER_MESSAGE):
                groups.append([])
                used = 0
            groups[-1].append(line)
            used += size
        messages = []
        for index, group in enumerate(groups, 1):
            part = f"（{index}/{len(groups)}）" if len(groups) > 1 else ""
            text = "\n".join(self._header_lines(strategy_name, len(symbols), part) + group)
            messages.append((self._title(strategy_name) + part, text))
        return messages

    # ------------------------------------------------------------------ 加签与发送

    @staticmethod
    def signed_url(webhook_url: str, secret: str | None) -> str:
        """按钉钉加签规则为 Webhook URL 追加 timestamp 和 sign 参数。"""
        if not secret:
            return webhook_url
        timestamp = str(round(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{secret}"
        digest = hmac.new(
            secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
        ).digest()
        sign = quote_plus(base64.b64encode(digest))
        separator = "&" if "?" in webhook_url else "?"
        return f"{webhook_url}{separator}timestamp={timestamp}&sign={sign}"

    def send(
        self,
        symbols: list[str],
        strategy_name: str,
        webhook_key: str = "default",
    ) -> bool:
        """推送选股结果到钉钉群。

        Args:
            symbols: 选股结果代码列表。
            strategy_name: 策略名称，用于消息标题。
            webhook_key: 策略标识，用于路由到对应机器人。

        Returns:
            True 表示全部消息推送成功，False 表示存在失败。
        """
        url = self.settings.get_webhook_url(webhook_key)
        secret = self.settings.get_webhook_secret(webhook_key)
        messages = self._build_markdown(symbols, strategy_name)

        pushed = 0
        for title, text in messages:
            payload = {
                "msgtype": "markdown",
                "markdown": {"title": title, "text": text},
                "at": {"isAtAll": False},
            }
            try:
                resp = requests.post(
                    self.signed_url(url, secret),
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    timeout=10,
                )
                body = resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.error("钉钉推送请求异常 [%s]：%s", webhook_key, type(exc).__name__)
                continue

            if resp.status_code != 200 or not isinstance(body, dict) or body.get("errcode") != 0:
                # 不输出响应原文，避免服务端回显 access_token 或签名。
                logger.error("钉钉推送失败 [%s] HTTP状态=%s", webhook_key, resp.status_code)
                continue
            pushed += 1

        if pushed == len(messages):
            logger.info(
                "钉钉推送成功 [%s]，共 %d 只股票（%d 条消息）",
                webhook_key,
                len(symbols),
                len(messages),
            )
            return True
        return False