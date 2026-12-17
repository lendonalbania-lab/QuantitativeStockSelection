"""GitHub Actions 入口：缓存缺失或不完整时增量回填，然后执行任务。"""
import argparse
import os
import sqlite3
from datetime import timedelta

from main import _run_daily
from sequoia_x.core.config import DATA_PROVIDERS, Settings
from sequoia_x.core.logger import get_logger
from sequoia_x.data.engine import A_SHARE_CLOSE, DataEngine, shanghai_now
from sequoia_x.data.providers.base import ProviderError
from sequoia_x.data.selection import select_daily_engine

logger = get_logger(__name__)


def run(settings: Settings, mode: str, provider: str = "") -> None:
    if mode == "daily" and not settings.dingtalk_webhook_url.strip():
        raise ValueError("请配置 DINGTALK_WEBHOOK_URL")
    now = shanghai_now()
    end = now.date() if now.time() >= A_SHARE_CLOSE else now.date() - timedelta(days=1)
    sources = settings.provider_order() if mode == "daily" else [provider or settings.data_provider]
    failed: list[str] = []
    for source in sources:
        # 直接构造 DataEngine 会先做来源校验和建库；把每一步的失败都纳入处理，
        # 避免配置错误（缺 token、旧库误切源）在 daily 模式被静默忽略。
        try:
            engine = DataEngine(settings, source)
            # backfill 按每只股票的最后日期续传，已有历史不会重复下载。
            written = engine.backfill(day=end)
            logger.info("%s 历史更新完成，写入 %d 条行情", source, written)
        except (ProviderError, sqlite3.Error, OSError, ValueError) as exc:
            if mode != "daily":
                raise
            failed.append(f"{source}: {type(exc).__name__}")
            logger.warning("%s 历史更新失败，日常流程仍会尝试其他已配置行情源：%s", source, exc)

    if mode == "daily":
        if failed:
            logger.warning("以下行情源历史更新失败：%s", " | ".join(failed))
        _run_daily(settings)
    elif mode == "sync-only":
        select_daily_engine(settings, only=sources[0])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["daily", "backfill", "sync-only"], default="daily")
    parser.add_argument("--provider", choices=["", *DATA_PROVIDERS], default="")
    args = parser.parse_args()
    # 维护模式也能在没有机器人凭据时运行。
    if args.mode != "daily":
        os.environ.setdefault("DINGTALK_WEBHOOK_URL", "")
    run(Settings(), args.mode, args.provider)


if __name__ == "__main__":
    main()
