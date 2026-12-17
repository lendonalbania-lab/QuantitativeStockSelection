"""GitHub Actions 入口分派与容错测试。"""

import sqlite3
from unittest.mock import MagicMock, patch

import pytest

from scripts import actions_run
from sequoia_x.data.providers.base import ProviderError


def make_settings(webhook: str = "https://example.invalid/hook", **kwargs):
    from sequoia_x.core.config import Settings

    return Settings(_env_file=None, dingtalk_webhook_url=webhook, **kwargs)


def test_daily_requires_webhook() -> None:
    settings = make_settings(webhook="   ")
    with pytest.raises(ValueError, match="DINGTALK_WEBHOOK_URL"):
        actions_run.run(settings, "daily")


def test_maintenance_modes_do_not_require_webhook(monkeypatch) -> None:
    """维护模式（backfill / sync-only）无需机器人凭据即可运行。"""
    monkeypatch.delenv("DINGTALK_WEBHOOK_URL", raising=False)
    seen = {}
    monkeypatch.setattr(
        actions_run,
        "Settings",
        lambda: make_settings(webhook="") or seen.setdefault("built", True),
    )

    def fake_run(settings, mode, provider):
        seen["mode"] = mode
        seen["provider"] = provider
        seen["webhook"] = settings.dingtalk_webhook_url

    monkeypatch.setattr(actions_run, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["actions_run", "--mode", "backfill"])
    actions_run.main()
    assert seen["mode"] == "backfill"
    assert seen["webhook"] == ""


def test_daily_backfills_all_configured_sources() -> None:
    settings = make_settings(data_provider="tickflow", data_provider_fallbacks=["baostock"])
    engine_for = {}
    written = []

    def fake_engine(settings_arg, source):
        engine = MagicMock()
        engine.backfill.return_value = {"tickflow": 10, "baostock": 20}[source]
        engine_for[source] = engine

        def record(day):
            written.append(source)
            return engine.backfill.return_value

        engine.backfill.side_effect = record
        return engine

    with (
        patch.object(actions_run, "DataEngine", side_effect=fake_engine),
        patch.object(actions_run, "_run_daily") as run_daily,
    ):
        actions_run.run(settings, "daily")

    assert written == ["tickflow", "baostock"]
    run_strategies_called = run_daily.call_count
    assert run_strategies_called == 1
    assert "tickflow" in engine_for and "baostock" in engine_for


def test_daily_tolerates_single_source_failure() -> None:
    """单源回填失败不能阻断日常流程，但失败源要被记录。"""
    settings = make_settings(data_provider="tickflow", data_provider_fallbacks=["baostock"])

    def fake_engine(settings_arg, source):
        engine = MagicMock()
        if source == "tickflow":
            engine.backfill.side_effect = ProviderError("拒绝访问")
        else:
            engine.backfill.return_value = 5
        return engine

    with (
        patch("sys.argv", ["actions_run"]),
        patch.object(actions_run, "DataEngine", side_effect=fake_engine),
        patch.object(actions_run, "_run_daily") as run_daily,
        patch.object(actions_run.logger, "warning") as warn,
    ):
        actions_run.run(settings, "daily")

    run_strategies_called = run_daily.call_count == 1
    assert run_strategies_called
    logged = " ".join(str(call) for call in warn.call_args_list)
    assert "tickflow" in logged


def test_backfill_mode_propagates_failure() -> None:
    settings = make_settings(data_provider="baostock")

    def boom(*args, **kwargs):
        raise sqlite3.OperationalError("disk error")

    with patch.object(actions_run, "DataEngine", side_effect=boom):
        with pytest.raises(sqlite3.Error):
            actions_run.run(settings, "backfill", "baostock")


def test_sync_only_targets_requested_provider() -> None:
    settings = make_settings()
    engine = MagicMock()
    engine.backfill.return_value = 0
    with (
        patch.object(actions_run, "DataEngine", return_value=engine),
        patch.object(actions_run, "select_daily_engine") as select,
    ):
        actions_run.run(settings, "sync-only", "baostock")
    select.assert_called_once_with(settings, only="baostock")
