# 基金交易模拟引擎

## 运行示例

```bash
uv run python scripts/example_simulation.py
```

示例使用临时数据库，全部日历、产品规则和单位净值显式标记为 synthetic。不会联网、不会访问真实账户，也不会向默认金融数据库写入测试记录。

示例初始资金为 1,000 元，申购 100 元，单位净值为 2，确认 50 份。随后赎回 25 份，单位净值为 2.2，到账 55 元。零费率为示例假设。最终可用现金为 955 元，持有 25 份、估值 55 元，模拟总资产为 1,010 元，模拟盈亏为 10 元。

可将演示保存到独立路径并重复执行，第二次执行不重复扣款。

```bash
uv run python scripts/example_simulation.py --database /tmp/fundpilot-synthetic.sqlite3
```

## 输入契约

| 对象 | 主要内容 |
| --- | --- |
| FundCalendar | 产品开放日、完整覆盖范围、来源、版本、可用时间、数据类型 |
| ProductRules | 基金代码与份额类别、有效日期、规则来源、费率、折扣、限制、精度、确认和到账偏移 |
| NAV | 对应日期的单位净值、公布时间、获取时间、可用时间、来源、版本、估值标记 |

所有业务时间必须带时区，业务日期统一换算为 Asia/Shanghai。金额参数传入 Decimal，规则和净值 JSON 使用十进制字符串。禁止浮点金额。基金代码保留前导零。

生产真实数据应由 Phase 2 的适配层提供，需验证来源与适用产品。`data_mode="actual"` 仍是模拟运行，系统没有真实交易能力。净值缺失、未发布、尚未获取、估值或数据类型不匹配时不确认订单。

## 调用顺序

1. 打开 SQLiteStore 并创建 SimulationRepository。
2. 注入产品开放日和有效规则，构造 SimulationEngine。
3. 调用 create_account 创建隔离账户。
4. 调用 submit，以稳定 order_id 提交 BUY 金额或 SELL 份额，并记录触发原因。
5. 调用 advance，传入当前时点及已经可用的单位净值。多次调用安全，缺失单位净值时保留冻结。
6. 分红登记时先推进应确认的订单，再调用 record_dividend。advance 负责到期支付或红利再投资。
7. 调用 snapshot，显式提供每只持仓的估值单位净值日。缺少对应可用单位净值时拒绝快照，不静默使用过期值。
8. 使用 repository.history 导出完整日志，repository.replay 还原任意已提交 revision。

账户状态的业务时间只能向前推进。相同幂等请求可重试，重复标识携带不同参数会报错。账户返回对象是数据库状态的副本，对其修改不会直接写库。

## 状态与余额

申购依次经过 CREATED、SUBMITTED、PENDING_NAV、PENDING_CONFIRMATION 和 COMPLETED。赎回在确认后另经过 PENDING_SETTLEMENT，到账后才 COMPLETED。拒绝、撤销和明确登记失败分别使用 REJECTED、CANCELLED 和 FAILED。

| 余额 | 含义 |
| --- | --- |
| available_cash | 可以申请新的申购的现金 |
| frozen_cash | 已受理但未确认的申购本金 |
| unsettled_cash | 已确认但未到账的赎回净额 |
| dividend_receivable | 已登记但未支付或再投资的分红 |
| lot.shares | 已确认剩余份额，包含冻结份额 |
| lot.frozen_shares | 尚未确认的赎回申请占用的份额 |
| lot.cost | 剩余批次投入成本，含申购费 |

总资产为可用现金、冻结现金、在途资金、分红应收款及持仓市值之和。累计投入当前仅包含初始资金，后续入金、出金和资金流绩效属于后续阶段。

## 恢复与限制

业务命令及日志原子提交，进程在提交前中断时由 SQLite 恢复到上次提交的状态。重启后打开同一数据库，再调用 advance 即可继续。已匹配的单位净值和产品规则保存在订单里，确认阶段无需重新获取它们。

本阶段已通过离线算例和恢复测试。真实基金规则、日历和销售渠道费率尚未对接，树莓派实机尚未验证。更多精度、持有期限、分红与不支持业务的说明见[技术决策](../decisions/0004-phase-3-simulation-engine.md)。
