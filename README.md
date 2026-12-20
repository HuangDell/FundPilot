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

已提供持久化日频入口 `scripts/run_paper_day.py`，支持 Cash、Buy and Hold 和 Fixed DCA，
具备独立账户、每日幂等、中断回滚和 JSON 日报。入口读取本地已公布净值及显式产品规则，
所需数据缺失时暂停新信号。当前需逐次执行，自动调度和连续运行观察待完成。
参数、准备步骤及限制见 [P5 运行说明](docs/simulation/phase5-paper-trading.md)。

## Raspberry Pi 原生部署

当前采用 uv 虚拟环境，后续接入 systemd，Docker 为可选方案。树莓派上已通过 188 项离线测试及实际日频采集验证，尚未启动自动任务或完成连续运行验收。
SSD 工具与缓存目录、安装和复现命令见 [原生运行说明](docs/deployment/raspberry-pi-native.md)。
