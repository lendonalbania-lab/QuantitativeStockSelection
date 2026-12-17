"""策略基类模块：定义所有选股策略的抽象接口。"""

from abc import ABC, abstractmethod

from sequoia_x.core.config import Settings
from sequoia_x.data.engine import DataEngine


class BaseStrategy(ABC):
    """选股策略抽象基类。

    所有具体策略必须继承此类并实现 run() 方法。

    Attributes:
        webhook_key: 策略对应的钉钉机器人 webhook 标识，用于路由到不同机器人。
            默认为 'default'，将使用 Settings.dingtalk_webhook_url。
            子类可覆盖此属性以路由到专属机器人，例如 'ma_volume'。
        display_name: 策略中文显示名，用于钉钉播报标题、正文与日志。
            默认为空，主程序会安全回退到英文类名，新增策略无需强制配置。
    """

    webhook_key: str = "default"
    display_name: str = ""

    def __init__(self, engine: DataEngine, settings: Settings) -> None:
        """
        初始化策略。

        Args:
            engine: DataEngine 实例，用于读取行情数据。
            settings: Settings 实例，用于读取配置。
        """
        self.engine = engine
        self.settings = settings

    @abstractmethod
    def run(self) -> list[str]:
        """
        执行选股逻辑，返回选中的股票代码列表。

        Returns:
            满足策略条件的股票代码列表，如 ['000001', '600519']。
            无选股结果时返回空列表。
        """
        ...
