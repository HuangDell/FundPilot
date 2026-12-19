# 真实基金规则接入

`scripts/fetch_fund_rules.py` 通过 AKShare 获取当前公开的申购费率、赎回费率、申赎状态、购买起点、日累计限额和交易日历，并转换成 Phase 3 的 `FundCalendar` 与 `ProductRules`。

```bash
uv run python scripts/fetch_fund_rules.py 110020 \
  --confirmation-days 1 \
  --settlement-days 3 \
  --cutoff 15:00 \
  --output data/processed/fund-rules/110020.json
```

申购费率使用原始费率。响应中同时提供的天天基金优惠费率不会被当作支付宝费率。申购状态中的暂停字段会映射到 `purchase_suspended` 和 `redemption_suspended`。购买起点和日累计限额以响应数值保存。赎回费率边界会转换为持有日的严格上界，来源的“少于等于 6 天”会保存为 `days=7`。

确认天数、到账天数和申购截止时间不由当前公开响应可靠提供。命令要求显式传入这三个配置，生成结果会保存 `assumptions`。`configs/funds/110020-timing.json` 是待根据基金合同或销售渠道复核的示例配置，不能视作已确认的产品事实。

生成的 `calendar` 和 `rules` 使用 `data_mode=actual`，可以直接传给 `SimulationEngine`。规则的 `available_at` 是实际抓取时间，历史回测不得把它提前用于更早的决策时点。
