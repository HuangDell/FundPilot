# FundPilot

FundPilot 是面向个人投资者的基金量化研究与模拟投资平台，主要研究中国大陆场外公募基金。

## 开发环境

项目使用 Python 3.11+ 和 uv。初始化开发环境：

```bash
uv sync --group dev
uv run fundpilot init
```

运行测试和代码检查：

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

研究框架作为可选依赖安装：

```bash
uv sync --group dev --extra research
```

默认不启用真实交易、支付宝自动化或外部 AI 服务。核心代码和测试应保持离线可运行。

## CLI

```bash
uv run fundpilot version
uv run fundpilot init
uv run fundpilot config
uv run fundpilot doctor
```

`config` 输出经过校验的非敏感配置。`doctor` 创建本地数据目录和 SQLite 数据库，并执行健康检查。

## 开发验证

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```


## Phase 3 基金交易模拟

已提供独立模拟账户、申购赎回状态机、批次费用、冻结及在途资金、现金分红、
红利再投资、每日快照与持久化重放。运行离线 synthetic 完整流程示例。

```bash
uv run python scripts/example_simulation.py
```

默认只写临时数据库，示例输出均为模拟结果。接口与限制见
[模拟引擎说明](docs/simulation/phase3.md)。Phase 2 已提供基金净值、指数日线和交易日历的离线可测采集链路，实际采集命令为
`uv run fundpilot collect --universe configs/universe.json`。日频链路已通过 Raspberry Pi ARM64 实机验证，盘中数据和长期运行仍待验证，详见
[Phase 2 数据平台说明](docs/data/phase2-data-platform.md)。

## 场外基金历史回放

运行策略与交易引擎对接的离线 synthetic 示例。

```bash
uv run python scripts/example_fund_backtest.py
```

支持未知价申赎、冻结资金、批次费用和确认到账延迟。当前仅支持初始资金、
申购金额及赎回份额，详见 [回放说明](docs/strategies/fund-backtesting.md)。

## Phase 5 每日模拟投资

当前只运行一个持久化模拟账户，日频入口自动串联公开数据采集、质量检查、模拟交易与日报。
具备每日幂等、中断回滚、暂停记录与导出恢复，缺少数据时暂停。systemd 定时器已启用，
默认每天上海时间 21:00 至 23:30 每半小时检查，已完成日期不会重复生成交易。

```bash
.venv/bin/python -m fundpilot.scheduler --config configs/daily.json
systemctl list-timers fundpilot-daily.timer --all
```

默认使用 1,000 CNY 模拟资金，每 5 个成功开放日投入 100 CNY，不连接真实账户。
参数、状态和限制见 [P5 单账户运行说明](docs/simulation/phase5-paper-trading.md)。

## Raspberry Pi 原生部署

当前采用 uv 虚拟环境与 systemd，Docker 为可选方案。树莓派已通过单账户闭环离线测试、实际日频采集及 systemd 冷启动验证，自动任务已启用，连续运行验收尚未完成。备份恢复按当前要求暂缓。
SSD 工具与缓存目录、安装和复现命令见 [原生运行说明](docs/deployment/raspberry-pi-native.md)。

## 飞书机器人

已接入企业自建应用的长连接，群聊和私聊共用帮助、系统状态、最新日报、模拟持仓及
本地基金净值查询。群聊需 @机器人，首次使用需绑定本地使用者。
机器人独立常驻服务已启用，不修改现有日频任务。已完成本人绑定并记录实际消息成功回复，群聊和私聊尚未分别验收。
凭证留在 SSD 受限文件中，不提交 Git。已配置后，日频任务成功生成当天模拟日报时会推送至指定群。
可选的 AI 日报解读默认关闭，外发字段和接口配置见[飞书接入说明](docs/deployment/feishu.md)。
