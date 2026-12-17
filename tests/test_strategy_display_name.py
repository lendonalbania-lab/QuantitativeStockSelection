"""策略中文显示名：播报使用中文，未配置时安全回退英文类名。"""

from unittest.mock import Mock

import pytest

import main as main_module
from sequoia_x.strategy.base import BaseStrategy
from sequoia_x.strategy.high_tight_flag import HighTightFlagStrategy
from sequoia_x.strategy.limit_up_shakeout import LimitUpShakeoutStrategy
from sequoia_x.strategy.ma_volume import MaVolumeStrategy
from sequoia_x.strategy.private_placement import PrivatePlacementStrategy
from sequoia_x.strategy.rps_breakout import RpsBreakoutStrategy
from sequoia_x.strategy.turtle_trade import TurtleTradeStrategy
from sequoia_x.strategy.uptrend_limit_down import UptrendLimitDownStrategy


@pytest.mark.parametrize(
    ("strategy_cls", "expected"),
    [
        (MaVolumeStrategy, "均线放量金叉"),
        (TurtleTradeStrategy, "海龟交易"),
        (HighTightFlagStrategy, "高旗形整理"),
        (LimitUpShakeoutStrategy, "涨停洗盘"),
        (UptrendLimitDownStrategy, "上升趋势跌停"),
        (RpsBreakoutStrategy, "RPS动量突破"),
        (PrivatePlacementStrategy, "定增公告"),
    ],
)
def test_all_strategies_have_chinese_display_name(strategy_cls, expected):
    """每个内置策略都配置了中文名，且确实包含汉字。"""
    assert strategy_cls.display_name == expected
    assert any("\u4e00" <= char <= "\u9fff" for char in strategy_cls.display_name)


def test_notify_broadcasts_chinese_strategy_name():
    """_notify 推送给钉钉的策略名是中文，且路由仍走原 webhook_key。"""
    strategy = PrivatePlacementStrategy(engine=Mock(), settings=Mock())
    strategy.run = Mock(return_value=["300688"])
    notifier = Mock()
    notifier.send.return_value = True

    assert main_module._notify(strategy, notifier) is True

    kwargs = notifier.send.call_args.kwargs
    assert kwargs["strategy_name"] == "定增公告"
    assert kwargs["symbols"] == ["300688"]
    assert kwargs["webhook_key"] == "private_placement"


def test_notify_falls_back_to_class_name_without_display_name():
    """新增策略未配 display_name 时回退英文类名，不中断播报。"""

    class BareStrategy(BaseStrategy):
        def run(self):
            return ["000001"]

    strategy = BareStrategy(engine=Mock(), settings=Mock())
    strategy.run = Mock(return_value=["000001"])
    notifier = Mock()
    notifier.send.return_value = True

    main_module._notify(strategy, notifier)

    assert notifier.send.call_args.kwargs["strategy_name"] == "BareStrategy"
