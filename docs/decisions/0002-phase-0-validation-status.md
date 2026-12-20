# 0002 Phase 0 技术验证状态

日期：2026-12-19

## 环境

- 当前开发容器为 Linux x86_64，uv 锁文件解析环境使用 Python 3.12。
- Python 核心依赖可导入。
- PyPI 和东方财富站点 DNS 在本次验证期间不可用。

## 框架状态

uv.lock 已解析候选版本，但这不代表框架已安装或功能通过验证。

| Framework | 锁定版本 | 安装/功能验证 | 结论 |
| --- | --- | --- | --- |
| AKShare | 1.20.82 | 未安装，网络下载受阻，数据接口未测试 | 待验证 |
| xalpha | 0.13.0 | 未安装，核心回测未测试 | 待验证 |
| DuckDB | 2.0.1 | 未安装，SQL/持久化测试未测试 | 待验证 |
| PyArrow | 26.0.1 | 未安装，Parquet读写未测试 | 待验证 |
| QuantStats | 0.0.86 | 未安装，指标计算未测试 | 待验证 |
| PyPortfolioOpt | 1.6.0 | 未安装，优化功能未测试 | 待验证 |

## 风险和下一步

- 所有版本目前仅为解析结果，尚未评估 Python 3.11+ 兼容范围和 ARM64 wheel 可用性。
- PyPortfolioOpt 引入 cvxpy、osqp 等额外依赖，资源占用和 ARM64 安装能力需要单独评估。
- 网络恢复后，执行 `uv sync --all-extras --group dev`，逐个运行导入及最小功能测试，再执行 AKShare 公开接口测试。
- 本次并未调用外部金融接口，也未发送任何用户财务数据。

## 2026-12-19 后续验证结果

网络恢复后完成了候选依赖安装和最小功能测试。AKShare、DuckDB、PyArrow、QuantStats、PyPortfolioOpt 均通过导入及核心 smoke test。AKShare 的基金和指数接口已取得真实响应，详见 `docs/data/provider-evaluation.md`。xalpha 0.13.0 可导入，但 `policy.scheduled` 的当前调用只返回首个现金流，因此仅保留为参考，FundPilot 将实现可测试的自有交易模拟层。CJQuant 未发布至 PyPI，仓库声明 GPL-3.0，未纳入项目依赖。

ARM64 和 Raspberry Pi 5 尚未在目标设备实测。接口探测中的分红空表、东方财富限流及分钟行情失败均保留在本地 `data/raw/phase0` 的验证记录中，不能视为数据为零或接口永久不可用。

## 2026-12-20 非树莓派复核

- `scripts/validate_frameworks.py` 在 Python 3.12.16 x86_64 隔离环境通过。AKShare 1.20.82、DuckDB 2.0.1、PyArrow 26.0.1、QuantStats 0.0.86、PyPortfolioOpt 1.6.0 均完成导入及最小功能验证。
- xalpha 0.13.0 可以导入，但固定调用仍只记录一笔 `-100` 现金流，预期两笔 `-200` 未通过。FundPilot 继续使用自有交易模拟层。
- Docker 命令在当前开发机不存在，未将 Docker 验证标记为通过。
- 2026-12-20 在受控网络权限下重试分钟行情时，东方财富 Push2 服务器主动断开连接并被 AKShare 识别为临时限流。未把失败解释为空行情，也没有继续高频重试。分钟行情仍不能标记为通过。

## 2026-12-20 Raspberry Pi 后续验证

已在 Raspberry Pi 5 / ARM64 / Python 3.13.5 上完成核心与研究分析依赖安装、188 项离线测试、框架功能验证和实际日频采集。xalpha 本轮明确跳过。按用户偏好采用原生 uv 虚拟环境路线，Docker 保留为可选方案。详细证据及边界见 [原生运行说明](../deployment/raspberry-pi-native.md) 和 [决策 0008](0008-native-raspberry-pi.md)。
