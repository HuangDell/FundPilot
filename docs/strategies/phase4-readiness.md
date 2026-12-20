# Phase 4 阶段验收复核

## 本轮修复结果

2026-12-20 根据本复核及修正计划完成代码修复，以下原始问题记录保留作历史证据。

- XIRR 现金流符号已修正，100 到 110、同日追加 50 后到 165、期末追加资金三个样例均约为 10%。求根失败不再输出零。
- 统一现金流分段收益，首次 1% 费用的 TWR 和回撤均为 -1%，下跌 50% 同时入金的 TWR 和回撤均为 -50%。额外覆盖交易前峰值与费用引起的回撤。
- 年化收益采用 TWR。日频风险指标剔除外部资金，Sortino 年化尺度修正，使用 252 个观测、无风险及目标收益为零。收益序列从初始资金开始，首日包含初始交易费用。
- 只有显式提供完整交易日列表并与快照一致、至少两个完整收益区间时才输出日频波动率。零波动的 Sharpe、零下行波动的 Sortino、同日 XIRR 等为 `null`，原因位于 `metric_reasons`。
- `compare` 核验完整时间、入金、配置和实际市场输入，策略身份与参数允许不同。缺少实验输入的旧结果拒绝比较。
- 两个引擎均复制策略，重复运行同一个未执行 DCA 实例结果一致。简化引擎另覆盖 Rebalance。
- 场外回放复用绩效计算。本地 JSON 报告保存完整输入、数据及规则字段、可用时间、账户订单、假设、原因、比较，以及保存时的 Git 版本和 dirty 状态。默认拒绝覆盖。
- 三个基准的相同条件比较，以及两个引擎的报告读取、重建输入和重跑一致性通过。未完成订单不强制结算。
- 最新离线验证为 `pytest --cov=fundpilot` 173 passed，总覆盖率 87%，`ruff check .`、`ruff format --check .`、`mypy src` 和 `git diff --check` 通过。synthetic 场外示例输出可解析 JSON。

### 接口变化与保留限制

简化引擎入金时间必须精确匹配已有决策时点。调用方为日频风险年化提供 `trading_days`，
并负责其开放日覆盖完整性。指标值允许为空。两个引擎的策略实例均应尚未执行，
自定义策略需可深复制，其状态需能以 JSON 表达。不会自动重置一个已经被调用方执行过的实例。

数据以完整实际输入留存作为标识，已有供应商版本字段保留，缺失的来源版本和发布时间不会补造。
报告保存当前 Git revision 与 dirty 标记，不内嵌源代码补丁，未提交代码需要另外保留才能长期复现。
报告不自动加载任意 Python 策略类，重放时由调用方显式创建策略并校验输入模型。

参数搜索、研究验证、独立超额收益指标、场外新增资金及完整再平衡仍为待办。
本轮不改变真实数据可用时间，不访问生产数据库，不启动 P5。
P4 保持 IN PROGRESS，P5 保持 Pending。真实渠道和 Raspberry Pi ARM64 仍未验证。

## 原始复核结论

2026-12-20 在 Linux x86_64、Python 3.12.16 开发环境完成离线复核。
Phase 4 保持 IN PROGRESS，Phase 5 保持 Pending。
策略协议、四个基准策略和场外基金交易回放已经落地，但绩效正确性、
对照实验约束和实验追溯仍有阻塞项，暂未满足完整阶段验收条件。

本次仅进行代码审查、离线重现和计划校正，没有修改交易或绩效计算实现，
没有启动持续模拟服务，也没有修改生产数据。

## 已执行验证

- `UV_CACHE_DIR=/tmp/fundpilot-uv-cache uv run --no-sync pytest --cov=fundpilot --cov-report=term-missing` 通过，146 passed，总语句覆盖率 88%。
- `uv run --no-sync ruff check .` 通过。
- `uv run --no-sync ruff format --check .` 通过，70 个文件符合格式。
- `uv run --no-sync mypy src` 通过，38 个源码文件无类型检查错误。
- `uv run --no-sync python scripts/example_fund_backtest.py` 执行成功，输出可解析 JSON，示例期末资产为 148.53，全部为 synthetic 模拟结果。

以上 uv 命令均使用 `/tmp/fundpilot-uv-cache` 缓存。现有测试通过不能证明下列边界正确，
本次额外使用独立 synthetic 输入逐项重现问题。

## 发现的问题

### 高优先级问题

1. `src/fundpilot/backtesting/metrics.py` 的 `_xirr` 现金流符号不一致。
   初始投入和期末资产均记为负数，新增投入记为正数。
   无额外现金流、持有整整 365 天、资产从 100 增至 110 的样例输出 XIRR 为 0，
   应为约 0.1。未求出根又被 `or 0.0` 转成零收益，调用方无法区分计算失败与真实零收益。

2. `metrics.py` 直接以资产余额计算风险序列，没有统一剔除外部现金流，
   且收益序列从首次交易后的快照起算。
   100 元买入后价格下跌 50%，同时新增 100 元时，TWR 为 -0.5，最大回撤却为 0。
   首次申购费用为 1%、随后价格不变时，盈亏为 -1，TWR 与最大回撤却都为 0。
   `_returns` 同样会将新增投入作为区间收益的一部分。
   此外 Sortino 使用已经年化的下行波动率后，分子仅乘以 `sqrt(252)`，年化尺度不一致。
   后续应统一现金流时序、初始费用基准和指标定义，并增加独立数值回归测试。

3. `src/fundpilot/backtesting/engine.py` 的 `compare` 仅检查初始资金和快照数量。
   相同长度但日期完全不同的两组回测可通过，新增投入不同的两组回测也可通过。
   当前结果没有保存完整配置和数据版本，比较函数也无法核验费用、投资范围及规则版本。
   在补齐实验元信息前，不能把该结果整理函数当作公平对照实验的完整保证。

### 其他验收缺口

4. `FixedDcaStrategy` 和 `RebalanceStrategy` 用 `_decisions` 保存内部状态。
   复用同一个定投实例、`interval=3`、两个决策点时，第一次运行在首日交易，第二次在次日交易。
   现有确定性测试每次新建实例，因此未覆盖复用场景。
   后续需要明确每次运行的新实例契约或实现状态重置，并验证重启后的决策频率。
   这直接关系到 Phase 5 的持续运行和幂等性设计。

5. 参数搜索、实验自动持久化尚未实现。
   `FundBacktestResult` 可导出订单、账户、假设和快照，尚未提供统一绩效和基准比较报告，
   也未保存完整输入配置、数据版本与代码版本。
   简化引擎已有外部新增资金和再平衡，场外基金回放适配器尚未接入两项功能。
   原生按金额赎回信号仍会被适配器拒绝，因此 S004 的完整再平衡无法通过该适配器运行。

## 重现关键问题

在项目根目录运行以下离线命令，仅构造 synthetic 输入，不读写项目数据库。
打印值记录当前缺陷，修复后应将对应预期纳入正式回归测试。

```bash
UV_CACHE_DIR=/tmp/fundpilot-uv-cache uv run --no-sync python - <<'PY'
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from fundpilot.backtesting.engine import BacktestEngine, BacktestError, compare
from fundpilot.backtesting.models import BacktestConfig, BacktestPoint, CashFlow
from fundpilot.strategies.baseline import BuyAndHoldStrategy, CashStrategy, FixedDcaStrategy


def point(day, value):
    at = datetime.combine(day, time(20), ZoneInfo("Asia/Shanghai"))
    price = {"symbol": "x", "day": day, "value": value, "available_at": at}
    return BacktestPoint(day=day, at=at, prices={"x": price})


def run(strategy, points, fee="0", flows=()):
    config = BacktestConfig(initial_cash=D("100"), fee_rate=D(fee))
    return BacktestEngine().run(strategy, points, config, flows)


start = date(2024, 1, 1)
annual = [point(start, "1"), point(start + timedelta(days=365), "1.1")]
print("XIRR, expected 0.1", run(BuyAndHoldStrategy("x"), annual).metrics["xirr"])

flat = [point(start, "1"), point(start + timedelta(days=1), "1")]
fees = run(BuyAndHoldStrategy("x"), flat, fee=".01").metrics
print("Fee TWR and drawdown, expected -0.01 each", fees["twr"], fees["maximum_drawdown"])

fall = [point(start, "1"), point(start + timedelta(days=1), "0.5")]
flows = [CashFlow(at=fall[-1].at, amount=D("100"), reason="synthetic contribution")]
loss = run(BuyAndHoldStrategy("x"), fall, flows=flows)
print("Drawdown with deposit, expected -0.5", loss.metrics["maximum_drawdown"])

cash = run(CashStrategy(), flat)
shifted = [point(start + timedelta(days=i), "1") for i in (10, 11)]
for label, other in (("dates", run(CashStrategy(), shifted)),
                    ("cash flows", run(CashStrategy(), flat, flows=flows))):
    try:
        compare([cash, other])
    except BacktestError as error:
        print(f"Unequal {label} rejected", error)

strategy = FixedDcaStrategy("x", D("10"), interval=3)
first = run(strategy, flat)
second = run(strategy, flat)
print("Reused strategy deterministic, expected True", first == second)
PY
```

## 对照 PLAN.md 验收标准

| 标准 | 当前证据与结论 |
| --- | --- |
| 至少三个基准策略可运行 | 已有 Cash、Buy and Hold、Fixed DCA 的离线测试，简化引擎另有 Rebalance 测试 |
| 至少两个候选策略可比较 | 有结果整理接口，时间范围、现金流及实验配置一致性检查不足 |
| 相同数据及配置结果一致 | 新建策略实例的确定性样例通过，复用有状态实例不满足 |
| 完整回测报告可导出 | 场外回放可导出交易与快照 JSON，统一绩效、比较及实验元信息仍待补 |
| 每次交易触发原因可追踪 | 简化交易记录和场外模拟订单历史均保留原因，相关测试通过 |
| 不使用决策时尚未公开的数据 | 已有价格可用时间、未来规则拒绝、历史修订及成交版本固定测试，限定为已覆盖的离线输入契约 |

## 修复顺序与后续阶段

后续实施以 [P4 修正计划](phase4-correction-plan.md) 为准。
该计划将本轮修复与后续研究待办分开，并提出 P5 最小范围的准入建议。
以下顺序保留为本次复核时的初步安排。

1. 优先修复 XIRR、现金流调整后的绩效和首次交易费用遗漏，补充数值回归测试。
2. 补齐公平比较约束、实验输入版本记录及完整报告持久化。
3. 明确策略实例生命周期，补齐场外回放的新增资金与再平衡执行计划。
4. 完成参数搜索及研究验证任务，明确 P1 研究策略的后续安排。
5. 重新执行 P4 验收后，进入 P5 的配置化日频模拟、任务幂等和重启恢复开发。

当前真实历史净值缺少当时发布时间，产品规则仍主要是采集时点快照。
这些输入限制继续保留，禁止为了回测可运行而回填未经证实的可用时间。
Raspberry Pi ARM64、真实渠道对照及长期运行均未在本次验证。
