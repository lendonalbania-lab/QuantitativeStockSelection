# Sequoia-X 项目长期记忆

## 用户偏好与约定
- 钉钉选股播报的「策略」字段显示**中文名**：由各策略类的 `display_name` 决定，新增策略须配中文名；未配置时安全回退英文类名（`main.py::_notify`）。
- 7 个内置策略中文名：海龟交易 / 均线放量金叉 / 高旗形整理 / 涨停洗盘 / 上升趋势跌停 / RPS动量突破 / 定增公告。
- 钉钉机器人自定义关键词填 `Sequoia` 即可覆盖全部消息（播报和告警标题都含 `Sequoia-X`）；加签与关键词是 AND 关系。

## 本机验证方法
- 项目自带 venv 与缓存 python.exe 的 launcher 均损坏（exit 5），`uv sync` 不可用。
- 可靠做法：WorkBuddy Python 3.13 + 腾讯云 PyPI 镜像，`pip install --target .deps-verify`，再用 `PYTHONPATH` 指向项目根与 `.deps-verify` 跑 pytest；akshare 必须装 lock 版 1.18.60。
- 全量测试固有失败：`tests/test_data_engine.py::test_unique_symbol_date_constraint` 在 Windows 上 sqlite 临时文件锁 PermissionError，CI（Linux）不受影响，非代码问题。
