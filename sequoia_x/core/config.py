"""配置管理模块：通过 pydantic-settings 从环境变量或 .env 文件加载系统配置。"""

from pathlib import Path
from typing import Literal, get_args

from pydantic import Field, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DataProvider = Literal["baostock", "akshare", "tushare", "tickflow"]
DATA_PROVIDERS = get_args(DataProvider)
BAOSTOCK_DB_PATH = "data/sequoia_v2.db"
DEFAULT_DB_PATH = "data/sequoia_v2_tickflow.db"

WEBHOOK_PREFIX = "STRATEGY_WEBHOOK_"
SECRET_PREFIX = "STRATEGY_SECRET_"


class Settings(BaseSettings):
    db_path: str = DEFAULT_DB_PATH
    start_date: str = "2024-01-01"
    data_provider: DataProvider = "tickflow"
    data_provider_fallbacks: list[DataProvider] = Field(default_factory=list)
    data_provider_timeout_seconds: PositiveInt = 240
    data_run_timeout_seconds: PositiveInt = 600
    data_min_daily_coverage: float = Field(default=0.9, gt=0, le=1)
    tushare_token: SecretStr | None = None
    dingtalk_webhook_url: str = Field(repr=False)
    dingtalk_secret: SecretStr | None = Field(default=None, repr=False)
    strategy_webhooks: dict[str, str] = Field(default_factory=dict, repr=False)
    strategy_secrets: dict[str, str] = Field(default_factory=dict, repr=False)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",  # 让 Pydantic 放行未定义的变量
        hide_input_in_errors=True,
    )

    @model_validator(mode="before")
    @classmethod
    def collect_dotenv_routes(cls, values):
        """Pydantic 的 dotenv 源会传入未声明的策略前缀项。"""
        if isinstance(values, dict):
            values = dict(values)
            for prefix, field in ((WEBHOOK_PREFIX, "strategy_webhooks"),
                                  (SECRET_PREFIX, "strategy_secrets")):
                routes = dict(values.get(field) or {})
                for key, value in values.items():
                    if key.upper().startswith(prefix) and isinstance(value, str) and value.strip():
                        routes[key[len(prefix):].lower()] = value.strip()
                values[field] = routes
        return values

    @model_validator(mode="after")
    def validate_data_providers(self) -> "Settings":
        order = self.provider_order()
        if len(order) != len(set(order)):
            raise ValueError("主数据源和备用数据源不得重复")
        if "tushare" in order:
            self.require_tushare_token()
        return self

    def provider_order(self) -> list[DataProvider]:
        return [self.data_provider, *self.data_provider_fallbacks]

    def require_tushare_token(self) -> str:
        if self.tushare_token is None or not self.tushare_token.get_secret_value().strip():
            raise ValueError("启用 Tushare 需要设置 TUSHARE_TOKEN")
        return self.tushare_token.get_secret_value().strip()

    def database_path(self, provider: DataProvider | None = None) -> str:
        if provider is None:
            provider = self.data_provider
        if provider == self.data_provider and "db_path" in self.model_fields_set:
            using_old_default = (
                provider == "tickflow"
                and "data_provider" not in self.model_fields_set
                and Path(self.db_path) == Path(BAOSTOCK_DB_PATH)
            )
            if not using_old_default:
                return self.db_path
        if provider == "baostock":
            return BAOSTOCK_DB_PATH
        if provider == "tickflow":
            return DEFAULT_DB_PATH
        return f"data/sequoia_v2_{provider}.db"

    def model_post_init(self, __context: object) -> None:
        """合并 STRATEGY_WEBHOOK_ / STRATEGY_SECRET_ 前缀的环境变量。"""
        import os

        webhooks: dict[str, str] = dict(self.strategy_webhooks)
        secrets: dict[str, str] = dict(self.strategy_secrets)
        for key, value in os.environ.items():
            # GitHub Actions 中未配置的 secret 会以空字符串注入，必须忽略，
            # 否则空值会覆盖掉默认 Webhook 的回退逻辑。
            if not value or not value.strip():
                continue
            upper = key.upper()
            if upper.startswith(WEBHOOK_PREFIX):
                webhooks[key[len(WEBHOOK_PREFIX) :].lower()] = value.strip()
            elif upper.startswith(SECRET_PREFIX):
                secrets[key[len(SECRET_PREFIX) :].lower()] = value.strip()

        object.__setattr__(self, "strategy_webhooks", webhooks)
        object.__setattr__(self, "strategy_secrets", secrets)

    def get_webhook_url(self, webhook_key: str) -> str:
        """按策略标识返回钉钉机器人 Webhook URL，缺省回退到默认机器人。"""
        return self.strategy_webhooks.get(webhook_key.lower(), "").strip() or self.dingtalk_webhook_url.strip()

    def get_webhook_secret(self, webhook_key: str) -> str | None:
        """按策略标识返回钉钉加签密钥，缺省回退到全局 DINGTALK_SECRET。"""
        key = webhook_key.lower()
        if key in self.strategy_secrets:
            return self.strategy_secrets[key].strip() or None
        # 专属机器人使用自己的密钥，不能把默认机器人的签名发给另一个机器人。
        if self.get_webhook_url(key) != self.dingtalk_webhook_url.strip():
            return None
        if self.dingtalk_secret is None:
            return None
        value = self.dingtalk_secret.get_secret_value().strip()
        return value or None


_settings: Settings | None = None


def get_settings() -> Settings:
    """返回全局 Settings 单例。

    首次调用时从环境变量或 .env 文件加载配置。
    若必填字段（dingtalk_webhook_url）缺失，抛出 pydantic_core.ValidationError。

    Returns:
        Settings: 全局唯一的配置实例。

    Raises:
        pydantic_core.ValidationError: 当必填字段缺失或字段类型不匹配时抛出。
    """
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings