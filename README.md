# Sequoia-X: 王者回归 | The King Returns

> A 股量化选股系统 V2 | A-Share Quantitative Stock Selection System V2

---

## 简介 | Introduction

Sequoia-X V2 是面向 A 股市场的量化选股系统，基于现代 Python 工程化标准从零重构。
系统以 OOP 架构、向量化计算和增量数据更新为核心设计原则，每日收盘后自动选股并通过**钉钉自定义机器人**推送到群。

**推荐运行方式：GitHub Actions**——定时/手动触发，行情数据库用 Actions Cache 跨次持久化，无需自建服务器。也保留 Docker Compose 作为本地常驻方案。

系统默认从 TickFlow 免费服务获取 A 股日 K，历史和增量行情保存在本地 SQLite。也可以选择 BaoStock、AkShare 或 Tushare Pro，并自行配置备用顺序。

---

## 部署方式一览

| 方式 | 适用场景 | 文档 |
| --- | --- | --- |
| **GitHub Actions**（推荐） | 无人值守、定时 19:15 收盘后运行、手动补跑 | [下文](#github-actions-部署推荐) |
| Docker Compose | 有常驻主机、需要本地调度 | [下文](#docker-compose-本地常驻可选) |
| 本地直接运行 | 开发调试 | [快速开始](#快速开始本地) |

---

## GitHub Actions 部署（推荐）

### 1. 添加仓库 Secrets

进入 `Settings > Secrets and variables > Actions > New repository secret`，按下表添加：

| Secret | 必填 | 说明 |
| --- | --- | --- |
| `DINGTALK_WEBHOOK_URL` | ✅ | 默认钉钉机器人 Webhook（作为所有策略的 fallback 路由目标） |
| `DINGTALK_SECRET` | 否 | 加签密钥（`SEC` 开头），机器人安全设置选「加签」时必填 |
| `TUSHARE_TOKEN` | 否 | 主源或备用源为 Tushare 时必填 |
| `STRATEGY_WEBHOOK_<策略标识>` | 否 | 策略专属机器人，未配置则回退到默认 Webhook |
| `STRATEGY_SECRET_<策略标识>` | 否 | 策略专属加签密钥，未配置则回退到 `DINGTALK_SECRET` |

策略标识与内置策略一一对应：`MA_VOLUME`、`TURTLE`、`FLAG`、`SHAKEOUT`、`LIMIT_DOWN`、`RPS`、`PRIVATE_PLACEMENT`。例如 `STRATEGY_WEBHOOK_TURTLE`。完整清单见 `.github/workflows/daily.yml` 顶部 `env`。

> 安全建议：优先用「加签」而非「IP 段 / 关键词」。Actions 出口 IP 不固定，IP 段方式不适用；关键词方式需在消息中固定包含关键词。

### 2. 添加仓库 Variables（可选）

在 `Settings > Secrets and variables > Actions > Variables` 添加，用于覆盖默认值：

| Variable | 默认 | 说明 |
| --- | --- | --- |
| `DATA_PROVIDER` | `tickflow` | 主行情源：`baostock` / `akshare` / `tushare` / `tickflow` |
| `DATA_PROVIDER_FALLBACKS` | `[]` | 备用源 JSON 数组，如 `["baostock"]` |
| `START_DATE` | `2024-01-01` | 历史起始日；**改动会使行情缓存失效并触发重新回填** |

### 3. 定时与手动运行

- **定时**：`.github/workflows/daily.yml` 的 cron 为 `15 11 * * 1-5`（UTC），即**北京时间周一至周五 19:15**，收盘后运行。
- **手动**：`Actions > 每日选股与钉钉推送 > Run workflow`，参数：
  - `mode=daily`：正常选股并推送（默认）。
  - `mode=backfill`：单独回填历史，用 `data_provider` 指定源；适合全新部署或缓存失效时先初始化数据库。
  - `mode=sync-only`：仅增量同步指定源数据库，不推送。
  - `data_provider`：仅 `backfill` / `sync-only` 生效，留空则用仓库变量 `DATA_PROVIDER`。

**首次部署建议**：先手动跑一次 `mode=backfill` 把主源历史灌入缓存（配了备用源就对每个备用源各跑一次），之后定时任务即可只做增量更新，避免冷启动时在单次运行里拉全量历史。

### 4. 缓存与容错机制

- 行情 SQLite 位于 `data/`，用 `actions/cache` 按 `分支 + START_DATE` 前缀保存；每次成功运行写入一条以 `run_id` 标识的新缓存。
- 同一时刻只允许一个实例（`concurrency`），避免并发写 SQLite。
- 单源取数失败时记录 warning 并尝试其他已配置源；全部源不可用则任务失败并推送失败告警。
- 任一策略推送失败都会让任务标红，不会被其他成功消息掩盖。
- 每次运行（含失败）都会上传 `data/` 快照为 Artifact，保留 7 天，便于排查。
- **失败告警脚本不依赖项目虚拟环境**：即使依赖安装步骤失败，也能用 Python 标准库发出钉钉告警。
- CI（`.github/workflows/ci.yml`）在每次 push / PR 执行编译检查和全部测试。

---

## 内置策略 | Strategies

播报中的「策略」字段显示中文名（由各策略的 `display_name` 决定），下表同时列出中文播报名与英文类名：

| 播报名称 | 英文类名 | 说明 |
|---|---|---|
| **海龟交易** | TurtleTradeStrategy | 海龟突破：20日新高 + 成交额过亿 + 阳线防诱多，按流通市值排序 |
| **均线放量金叉** | MaVolumeStrategy | 均线+放量突破 |
| **高旗形整理** | HighTightFlagStrategy | 高而窄的旗形整理突破 |
| **涨停洗盘** | LimitUpShakeoutStrategy | 涨停洗盘回踩确认 |
| **上升趋势跌停** | UptrendLimitDownStrategy | 上升趋势中的跌停反包 |
| **RPS动量突破** | RpsBreakoutStrategy | 欧奈尔 RPS 相对强度突破 |
| **定增公告** | PrivatePlacementStrategy | 定向增发公告监控，使用 AkShare |

---

## 快速开始（本地）

### 环境要求

- Python >= 3.10
- 推荐 [uv](https://docs.astral.sh/uv/) 作为包管理器

### 1. 安装依赖

```bash
uv sync                      # 或 pip install .
uv sync --extra dev          # 含测试依赖
```

### 2. 配置

```bash
cp .env.example .env
# 至少填写 DINGTALK_WEBHOOK_URL；需要加签时填 DINGTALK_SECRET
```

| 行情源 | 设置 |
| --- | --- |
| TickFlow（默认） | `DATA_PROVIDER=tickflow`，免费日 K 服务，无需 API Key，SDK 随依赖安装。 |
| BaoStock | `DATA_PROVIDER=baostock`，无需凭据。 |
| AkShare | `DATA_PROVIDER=akshare`，逐股请求较多，可提前用 `--sync-only` 同步。 |
| Tushare Pro | `DATA_PROVIDER=tushare`，配置有相应权限的 `TUSHARE_TOKEN`。 |

备用列表默认为空，下例在 TickFlow 不可用时尝试 BaoStock：

```dotenv
DATA_PROVIDER=tickflow
DATA_PROVIDER_FALLBACKS='["baostock"]'
```

### 3. 首次回填历史

```bash
python main.py --backfill
python main.py --backfill --data-provider baostock   # 备用源单独回填
```

### 4. 日常运行

```bash
python main.py                                       # 更新行情、选股并推送
python main.py --sync-only --data-provider baostock  # 仅同步指定源
```

也可本地等价运行 Actions 的入口：

```bash
python -m scripts.actions_run --mode daily
python -m scripts.actions_run --mode backfill --provider tickflow
python3 scripts/dingtalk_alert.py --title "测试" --text "本地告警自检"
```

北京时间 15:00 前，日常任务和 `--sync-only` 使用最近已收盘的交易日；15:00 起使用当日，休市则跳过行情任务。行情类卡片会显示所用交易日和数据源。

---

## Docker Compose 本地常驻（可选）

Docker Compose 在北京时间周一至周五 19:15 通过容器内 `supercronic` 执行日常任务。容器使用 `linux/amd64`，因为锁定的 AkShare 依赖需要 x86-64；ARM 主机需 Docker 的 amd64 模拟支持。

首次部署先复制 `.env.example` 为 `.env`，填好行情源和钉钉配置。从宿主机 cron / 旧库迁移时，停用旧任务并复用 `./data` 下各数据源的 SQLite 文件；自定义主库路径可在 `.env` 设置 `DB_PATH=/app/data/custom.db`。

```bash
docker compose build
docker compose run --rm --no-deps a-stock python main.py --backfill
docker compose run --rm --no-deps a-stock python main.py --backfill --data-provider baostock  # 备用源按需
docker compose up -d
docker compose logs -f a-stock
```

已有完整历史的库可跳过对应回填。修改 `.env` 后重新 `docker compose up -d` 生效。

---

## 目录结构 | Project Structure

```
Sequoia-X/
├── main.py                      # 日常选股、回填和仅同步入口
├── pyproject.toml               # 依赖声明 + ruff/pytest 配置
├── .env.example                 # 环境变量模板
├── .github/workflows/
│   ├── daily.yml                # 定时/手动选股、缓存、钉钉告警
│   └── ci.yml                   # 编译检查与测试
├── scripts/
│   ├── actions_run.py           # Actions 入口：缓存回填 + 任务分派
│   └── dingtalk_alert.py        # 零依赖失败告警
├── data/                        # SQLite 数据库（运行时生成，不入 git）
├── sequoia_x/
│   ├── core/
│   │   ├── config.py            # Pydantic-settings 配置管理
│   │   └── logger.py            # rich 结构化日志
│   ├── data/
│   │   ├── engine.py            # 回填、增量和 SQLite 校验
│   │   ├── selection.py         # 盘后数据源选择
│   │   └── providers/           # 四家数据源适配器
│   ├── strategy/                # 各选股策略
│   └── notify/
│       └── dingtalk.py          # 钉钉 Webhook 推送
└── tests/                       # 属性测试（hypothesis）
```

---

## 数据说明

- **存储**　TickFlow 默认用 `data/sequoia_v2_tickflow.db`。选择 BaoStock 作主源或备用源时，默认库为 `data/sequoia_v2.db`。AkShare 和 Tushare 分别使用 `data/sequoia_v2_akshare.db` 和 `data/sequoia_v2_tushare.db`。
- **从旧版升级**　旧配置省略 `DATA_PROVIDER` 且 `DB_PATH` 为 `data/sequoia_v2.db` 时，程序使用新的 TickFlow 默认库；已有 BaoStock 数据保留在原文件。首次使用 TickFlow 前需运行 `python main.py --backfill`。
- **旧备用列表**　旧配置省略 `DATA_PROVIDER` 且已将 TickFlow 列入备用列表时，显式设置 `DATA_PROVIDER=baostock` 保留原顺序，或从备用列表移除 TickFlow。
- **自定义路径**　除上述旧配置外，`DB_PATH` 仅覆盖主源的数据库路径。显式选择 `DATA_PROVIDER=tickflow` 并将 `DB_PATH` 指向已有 BaoStock 行情的库时，来源校验会报错。
- **口径**　SQLite 存后复权 OHLC、以股计的成交量和以元计的成交额。各源复权算法和量额精度可能不同，行情历史按源分库。
- **BaoStock**　日更沿用逐股后复权查询，避免 0.9.4 未复权批量数据改变已有库口径。
- **切回 BaoStock**　在 `.env` 显式设置 `DATA_PROVIDER=baostock`；若备用列表中有 `baostock` 请移除。

---

## 许可证 | License

MIT
