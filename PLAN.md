# FundPilot Development Plan

## 1. Project Status

| Item | Current Status |
| --- | --- |
| Project | FundPilot |
| Version | 0.0.1 |
| Created | 2026-12-19 |
| Current Phase | Phase 5 IN PROGRESS（单账户日频闭环与 systemd 已启用，连续观察待完成，备份恢复暂缓） |
| Project Status | In Development |
| Target Platform | Raspberry Pi 5 8GB |
| Development Platform | Raspberry Pi 5 (ARM64), repository and persistent data on SSD under `~/repo` |
| Investment Market | Chinese OTC Mutual Funds |
| Investment Channel | Alipay |
| Initial Simulation Capital | 1,000 CNY |
| Real Trading | Manual |
| Deployment | Native ARM64，single-account systemd timer enabled |

长期开发规范请参阅 AGENTS.md。

本文档用于管理：

- 项目开发路线。
- 当前任务。
- 开发优先级。
- 功能验收标准。
- 技术验证结果。
- 已知问题。
- 待决策事项。

---

## 2. Project Vision

构建一个能够运行在 Raspberry Pi 5 上的个人金融量化研究平台。

系统应当具备以下能力：

1. 自动积累金融数据。
2. 自动监控基金及相关市场。
3. 自动执行投资策略。
4. 自动进行历史回测。
5. 自动管理模拟账户。
6. 自动评估策略表现。
7. 利用 AI 辅助研究和分析。
8. 在基金申赎截止时间前提供投资参考。
9. 持续评估投资方法的有效性。

最终用户能够通过 Web 界面或自然语言了解个人投资组合及市场情况。

真实资金操作由用户完成。

---

## 3. Development Strategy

### 3.1 开发优先级

P0：核心功能，直接影响系统正确性及可用性。

P1：重要功能，显著提升分析能力和使用体验。

P2：增强功能，可以在核心系统稳定后实现。

P3：长期研究方向，暂时不纳入主要开发路径。

### 3.2 任务状态

- [ ] Pending
- [x] Completed
- IN PROGRESS
- BLOCKED
- DEFERRED
- NEEDS VALIDATION

完成任务时，应同步记录验证结果。

### 3.3 开发思路

优先建立一个最小可运行流程。

第一条完整业务流程为：

获取基金历史净值 → 保存数据 → 执行固定定投回测
→ 生成模拟账户记录 → 计算投资收益 → 输出报告。

完成该流程后，再逐步增加其他数据源、策略和 AI 功能。

---

## 4. Roadmap

| Phase | Milestone | Priority | Status |
| --- | --- | --- | --- |
| 0 | 技术及可行性验证 | P0 | Completed |
| 1 | 项目基础设施 | P0 | Completed |
| 2 | 金融数据平台 | P0 | IN PROGRESS（已完成日频基础链路，盘中及扩展数据待补） |
| 3 | 基金交易模拟引擎 | P0 | Completed (offline synthetic validation) |
| 4 | 量化策略与回测 | P0 | IN PROGRESS（核心回放及本轮缺陷修复已验证，研究待办保留） |
| 5 | 持续模拟投资 | P0 | IN PROGRESS（单账户自动日频闭环已启用，连续观察待完成） |
| 6 | 数据可视化及管理界面 | P1 | Pending |
| 7 | AI分析与研究 | P1 | Pending |
| 8 | 自动报告与消息通知 | P1 | IN PROGRESS（飞书只读查询服务和长连接已部署，实际消息联调与主动推送待完成） |
| 9 | Raspberry Pi 生产部署 | P0 | IN PROGRESS（systemd 部署已验证，长期运行待观察，备份恢复暂缓） |
| 10 | 长期策略评估与优化 | P1 | Pending |
| 11 | 高级研究与扩展 | P2 | Pending |

ARM64 兼容性验证和最小化采集服务部署应提前进行，无需等待 Phase 9。

---

# Phase 0 — Technical Validation

## Objective

以最低成本验证项目核心技术路线，避免后续建立在不可用的框架或数据源上。

## 0.1 Environment Validation

Priority: P0

- [x] 检查 WSL Ubuntu 开发环境。
- [x] 检查 Raspberry Pi 操作系统（Debian 13.1，树莓派内核）。
- [x] 确认 Raspberry Pi 使用 64 位系统（aarch64）。
- [x] 确认 CPU 架构及可用内存（Pi 5，7.9 GiB）。
- [x] 检查磁盘容量及存储设备（SSD ext4，可用约 890 GiB）。
- [x] 验证 Python 3.11 或兼容版本。
- [x] 验证 uv 安装。
- [x] 验证 Docker 和 Docker Compose 版本及守护进程（28.5.1 / v2.40.2，未运行容器，本项目采用原生部署）。
- [x] 确认系统时间同步。
- [ ] 验证开发电脑与树莓派之间的网络连接。

## 0.2 Framework Evaluation

Priority: P0

对以下框架进行独立测试。

| Framework | Purpose | Status |
| --- | --- | --- |
| AKShare | 金融数据获取 | 1.20.82，日频公开接口已在 ARM64 验证 |
| xalpha | 基金净值及回测 | 0.13.0，x86_64 可导入但定投现金流有已知限制，ARM64 本轮跳过 |
| CJQuant | 场外基金回测 | Pending |
| DuckDB | 历史数据存储 | 2.0.1，ARM64 持久化重开通过 |
| PyArrow | Parquet读写 | 26.0.1，ARM64 往返通过 |
| QuantStats | 绩效分析 | 0.0.86，ARM64 指标检查通过 |
| PyPortfolioOpt | 组合优化 | 1.6.0，ARM64 最小波动组合通过 |

每个框架需要记录：

- 版本。
- 安装方式。
- Python 兼容性。
- x86_64 支持情况。
- ARM64 支持情况。
- 核心功能测试结果。
- 已知问题。
- 是否采用。
- 替代方案。

## 0.3 Data Source Evaluation

Priority: P0

- [x] 验证开放式基金列表获取。
- [x] 验证基金基本信息获取。
- [x] 验证基金单位净值获取。
- [x] 验证基金累计净值获取。
- [x] 验证基金分红数据获取（000001 返回 25 条，110020 返回空表）。
- [x] 验证指数历史行情获取。
- [ ] 验证指数分钟级行情获取（东方财富接口限流，待重试）。
- [x] 验证基金申购及赎回状态获取。
- [x] 验证基金费率获取。
- [x] 验证交易日历获取。
- [x] 对比至少两个来源的指数日行情字段（新浪/腾讯）。
- [x] 记录接口响应时间及调用限制。
- [ ] 确认数据使用授权范围。

## 0.4 Proof of Concept

Priority: P0

选择一只历史数据较完整的国内宽基指数场外基金。

完成以下流程：

- [x] 获取历史净值。
- [x] 保存至本地。
- [x] 模拟固定金额定投。
- [x] 计算基金持仓份额。
- [x] 计算账户总资产。
- [x] 计算累计盈亏。
- [x] 输出简单收益曲线。
- [x] 使用人工计算样本验证结果。

## Acceptance Criteria

- 至少一个基金净值来源验证可用。
- 至少一个指数行情来源验证可用。
- 至少一种本地持久化方案验证可用。
- 完成单基金定投模拟。
- 明确主要框架的采用或放弃依据。
- 形成技术验证报告。
- 未验证的 ARM64 依赖必须有明确记录。

## Deliverables

- docs/decisions/0001-technology-selection.md
- docs/data/provider-evaluation.md
- 可重复运行的技术验证脚本。
- 单基金回测示例。

---

# Phase 1 — Project Infrastructure

## Objective

建立统一、可维护的开发环境和基础代码结构。

## Tasks

### 1.1 Project Initialization

- [x] 初始化 Git 项目。
- [x] 创建 README.md。
- [x] 配置 pyproject.toml。
- [x] 配置依赖锁定文件。
- [x] 配置 .gitignore。
- [x] 创建 .env.example。
- [x] 建立 src 项目结构。
- [x] 建立 tests 目录。
- [x] 建立配置文件目录。

### 1.2 Core Components

- [x] 配置管理。
- [x] 环境变量管理。
- [x] 日志系统。
- [x] 时间管理。
- [x] 异常管理。
- [x] 文件路径管理。
- [x] 数据模型。
- [x] CLI 入口。
- [x] 应用版本管理。

### 1.3 Development Tools

- [x] 配置 pytest。
- [x] 配置 Ruff。
- [x] 配置基础类型检查。
- [x] 配置本地测试命令。
- [x] 建立离线测试样本。
- [x] 配置基础 CI 流程。

## Acceptance Criteria

- 新环境能够依据 README 完成安装。
- 项目能够通过统一命令启动。
- 能够执行离线测试。
- 核心模块不依赖外部网络即可导入。
- 配置及敏感信息与代码分离。

---

# Phase 2 — Financial Data Platform

## Objective

建立可靠的本地金融数据库。

本阶段是整个项目最重要的基础之一。

## 2.1 Fund Universe

Priority: P0

第一阶段研究范围：

| Category | Benchmark |
| --- | --- |
| 国内大盘 | 沪深300 |
| 国内中盘 | 中证500 |
| 国内小盘 | 中证1000 |
| 国内宽基 | 中证A500 |
| 成长板块 | 创业板指数 |
| 科技板块 | 科创50 |
| 红利风格 | 红利类指数 |
| 黄金 | 国内黄金价格 |
| 美国科技 | 纳斯达克100 |
| 美国宽基 | 标普500 |
| 债券 | 国内债券指数 |
| 现金类 | 货币基金 |

初期优先研究国内宽基指数基金。

每类基金先选择少量代表性产品作为测试对象。

基金池需要支持配置，不应硬编码。

## 2.2 Data Providers

Priority: P0

- [x] 设计统一 DataProvider 接口。
- [x] 实现主数据源（AKShare 基金净值、指数日线、交易日历）。
- [x] 实现备用数据源（指数新浪/腾讯适配器）。
- [x] 实现请求超时。
- [x] 实现有限重试及指数退避。
- [x] 实现调用频率控制。
- [x] 实现接口健康检查记录。
- [x] 实现数据来源追踪。
- [x] 实现有限期内存缓存。
- [x] 实现数据质量报告和隔离。

## 2.3 Database Design

规划的数据表中，以下 Phase 2 基础表已实现：

- [x] fund_nav
- [x] index_daily
- [x] trading_calendar
- [x] ingestion_jobs
- [x] provider_health
- [x] data_quality_events
- [x] data_versions

以下参考数据、扩展行情和运营表仍待实现：

- [ ] fund_info
- [ ] fund_share_class
- [ ] fund_manager
- [ ] fund_benchmark
- [x] fund_fee_rules（AKShare 当前规则快照）
- [x] fund_trading_rules（申赎状态、购买起点、日限额；交易时序仍需配置复核）
- [ ] fund_dividend
- [ ] fund_holdings
- [ ] fund_scale
- [ ] index_info
- [ ] index_minute
- [ ] index_valuation
- [ ] etf_daily
- [ ] exchange_rate
- [ ] data_snapshots

## 2.4 Historical Data Collection

Priority: P0

- [ ] 下载研究基金的全部可用历史净值。
- [ ] 下载主要指数历史日线。
- [ ] 下载基金分红记录。
- [ ] 下载历史基金费率及可获得的规则变更。
- [ ] 下载指数历史估值。
- [ ] 获取基金历史披露持仓。
- [ ] 获取基金成立及清盘记录。
- [ ] 实现增量更新。
- [ ] 实现断点续传。
- [ ] 实现数据修订记录。

目标历史范围为尽可能覆盖过去十年。

实际范围取决于基金成立时间及数据可用性。

## 2.5 Intraday Data Collection

Priority: P0

重点保存每天收盘前的市场状态。

- [ ] 实现指数行情采集。
- [ ] 实现 ETF 行情采集。
- [ ] 保存分钟级或五分钟级行情。
- [ ] 保存每日 14:30 数据快照。
- [ ] 保存每日 14:40 数据快照。
- [ ] 保存每日 14:50 数据快照。
- [ ] 保存每日收盘数据。
- [ ] 记录数据实际获取时间和延迟。

## 2.6 Data Quality

Priority: P0

- [ ] 重复记录检测。
- [ ] 日期缺失检测。
- [ ] 异常涨跌幅检测。
- [ ] 负数及非法净值检测。
- [ ] 数据过期检测。
- [ ] 不同来源一致性检测。
- [ ] 数据源失效告警。
- [ ] 基金分红及拆分异常识别。
- [ ] 数据质量评分。

## 2.7 Extended Data

Priority: P1

- [ ] CPI
- [ ] PPI
- [ ] PMI
- [ ] GDP
- [ ] M2
- [ ] LPR
- [ ] 国债收益率
- [ ] 美联储利率
- [ ] 美元指数
- [ ] 人民币汇率
- [ ] 国际黄金价格
- [ ] 市场成交额
- [ ] ETF份额变化
- [ ] 财经新闻及政策公告

## Acceptance Criteria

- 历史数据可以完整导入并查询。
- 重复执行采集任务不会产生重复记录。
- 数据源异常不会破坏已有数据。
- 数据缺失可以被发现并记录。
- 任意一条重要金融数据可以追溯来源。
- 支持基于指定时间点查询当时可用的数据。
- 最小化每日采集服务能够持续运行。
- 形成数据字典及数据源说明文档。

---

# Phase 3 — Fund Simulation Engine

## Objective

建立符合国内场外基金交易逻辑的模拟引擎。

## 3.1 Account Model

Priority: P0

- [x] 创建模拟账户。
- [x] 实现现金余额。
- [x] 实现冻结资金。
- [x] 实现在途资金。
- [x] 实现基金持仓。
- [x] 实现申购批次。
- [x] 实现持仓成本。
- [x] 实现账户总资产。
- [x] 实现账户每日快照。

## 3.2 Order Lifecycle

Priority: P0

定义订单状态：

- CREATED
- SUBMITTED
- PENDING_NAV
- PENDING_CONFIRMATION
- PENDING_SETTLEMENT
- COMPLETED
- CANCELLED
- REJECTED
- FAILED

实现：

- [x] 申购订单。
- [x] 赎回订单。
- [x] 订单取消。
- [x] 净值匹配。
- [x] 交易确认。
- [x] 资金到账。
- [x] 非交易日处理。
- [x] 交易限制检查。
- [x] 订单幂等处理。
- [x] 异常恢复。

## 3.3 Fee Engine

Priority: P0

- [x] 前端申购费。
- [x] 申购费折扣。
- [x] 按持有期限计算赎回费。
- [x] 分批申购与赎回。
- [x] A类和C类份额差异。
- [x] 固定费用与比例费用。
- [x] 分红处理。
- [x] 红利再投资。

## 3.4 Mandatory Test Cases

- [x] 周五截止时间后提交申购。
- [x] 节假日前提交申购。
- [x] 基金净值延迟公布。
- [x] 多次申购后部分赎回。
- [x] 不同持有期限的份额同时赎回。
- [x] 申购资金不足。
- [x] 赎回份额不足。
- [x] 基金暂停申购。
- [x] 资金尚未到账时再次申购。
- [x] 发生现金分红。
- [x] 重复执行同一个订单。
- [x] 处理历史费率变更。

## Acceptance Criteria

- 所有核心交易测试通过。
- 与人工计算的测试样本一致。
- 账户现金及份额满足守恒关系。
- 不允许重复扣款及重复确认。
- 可以重放完整的账户交易历史。
- 可以从中断状态安全恢复。

---

# Phase 4 — Strategy and Backtesting

## Objective

实现统一的策略开发和回测框架。

## 4.1 Strategy Interface

Priority: P0

- [x] 定义 Strategy 协议。
- [x] 定义 StrategyContext。
- [x] 定义 Signal 数据结构。
- [x] 实现策略注册。
- [x] 实现参数配置。
- [x] 实现策略版本管理。
- [x] 实现策略独立测试。

## 4.2 Baseline Strategies

Priority: P0

| ID | Strategy | Description |
| --- | --- | --- |
| S001 | Cash | 持有现金 |
| S002 | Buy and Hold | 买入并持有 |
| S003 | Fixed DCA | 固定金额定投 |
| S004 | Rebalance | 固定权重再平衡 |

## 4.3 Research Strategies

Priority: P1

| ID | Strategy | Description |
| --- | --- | --- |
| S101 | Value DCA | 估值定投 |
| S102 | Moving Average | 均线策略 |
| S103 | Momentum | 动量策略 |
| S104 | Mean Reversion | 均值回归 |
| S105 | Volatility Target | 波动率目标 |
| S106 | Fund Rotation | 基金轮动 |
| S107 | Risk Parity | 风险平价 |
| S108 | Multi-Factor | 多因子策略 |

## 4.4 Backtesting Engine

Priority: P0

- [x] 指定历史时间范围。
- [x] 指定初始资金。
- [x] 支持周期性新增资金（仅简化引擎，场外基金回放待接入）。
- [x] 支持不同投资频率。
- [x] 支持多个策略。
- [x] 支持多个基金。
- [x] 支持交易费用。
- [x] 支持申购及赎回延迟（FundBacktestEngine 复用 Phase 3，synthetic 离线验证）。
- [x] 支持历史账户快照。
- [x] 支持基准策略。
- [ ] 支持参数搜索。
- [x] 支持实验结果持久化（显式本地 JSON 路径，完整输入与比较，不覆盖已有文件）。

## 4.5 Performance Metrics

Priority: P0

- [x] 累计盈亏。
- [x] 总收益率（盈亏除以累计投入，与 TWR 独立记录）。
- [x] 年化收益率（TWR 按实际天数年化，无法定义时为空并说明原因）。
- [x] 最大回撤（现金流调整后的单位净值，包含首次费用与交易前峰值）。
- [x] 年化波动率（现金流调整序列，需要完整日频交易日历及足够样本）。
- [x] Sharpe Ratio（日频 252 年化，零分母为空）。
- [x] Sortino Ratio（现金流与年化尺度已修正，零分母为空）。
- [x] XIRR（投资者视角现金流，有限次数求根，失败为空）。
- [x] TWR（以初始资金为基准，按入金前后拆分收益）。
- [x] 交易次数。
- [x] 交易成本。
- [x] 资金利用率（由快照现金和持仓可计算）。
- [ ] 相对基准收益（已收紧 `compare` 的日期、现金流及实际输入检查，独立超额收益字段待实现）。

## 4.6 Research Validation

Priority: P0

- [x] 外部现金流一致性（固定 synthetic 验证矩阵）。
- [x] 未来数据泄露测试（价格可用时间回归）。
- [x] 样本外验证（固定训练/测试切分，参数只从训练区间选择）。
- [x] 滚动窗口验证（固定连续窗口）。
- [x] 参数敏感性分析（DCA 金额和频率固定网格）。
- [x] 不同市场阶段分析（固定上涨及下跌样本）。
- [x] 不同交易成本测试。
- [x] 不同初始资金测试。

## Acceptance Criteria

- 可以运行至少三个基准策略。
- 可以比较至少两个候选策略。
- 相同数据及配置产生一致结果。
- 可以导出完整回测报告。
- 可以追踪每一次交易的触发原因。
- 可以证明策略没有使用决策时尚未公开的数据。

---

# Phase 5 — Continuous Paper Trading

## Objective

建立持续运行的模拟投资环境。

## 5.1 Simulation Account

当前按用户要求只支持一个持久化模拟账户 `paper`，不开发多账户接入。

默认初始模拟资金 1,000 CNY，研究基金 110020，以每 5 个成功开放日投入 100 CNY 的固定定投进行观察。参数由 `configs/daily.json` 配置，全部资金与订单均为模拟。已有研究接口的账户标识仅保留用于历史读取及测试隔离。

资金与策略配置初始化后绑定，变更须显式迁移，不通过新建第二个日常账户处理。

## 5.2 Daily Workflow

当前已部署的最小日频任务在 Asia/Shanghai 每日 21:00 至 23:30 每半小时尝试一次，首次成功后当天后续运行只恢复已提交日报。下表为后续完整日内流程的规划，不表示这些任务均已部署。

| Time | Task |
| --- | --- |
| 07:00 | 更新隔夜市场数据 |
| 08:00 | 检查数据完整性 |
| 09:30 | 启动盘中行情采集 |
| Every 5 min | 更新关注指数行情 |
| 11:30 | 午间市场快照 |
| 14:30 | 投资策略预计算 |
| 14:40 | 生成决策快照 |
| 14:45 | 生成模拟投资报告 |
| 15:00 | 保存收盘行情 |
| 20:00–23:30 | 更新已公布的基金净值 |
| After NAV Update | 模拟订单确认与账户结算 |
| Daily | 备份关键数据（按用户要求暂缓） |

调度时间应支持配置。

对于延迟公布净值的基金，继续等待实际净值发布。

不得强制使用未确认的估算净值进行最终结算。

## 5.3 NAV Estimation

Priority: P1

- [ ] 建立基金与跟踪指数的映射。
- [ ] 获取盘中指数涨跌幅。
- [ ] 建立简单线性估值模型。
- [ ] 考虑现金仓位及跟踪误差。
- [ ] 保存估算结果。
- [ ] 获取实际公布净值。
- [ ] 计算估算误差。
- [ ] 按基金类别比较模型误差。

估算模型评估指标：

- MAE
- RMSE
- Bias
- Direction Accuracy
- Error Percentiles

## 5.4 最小日频范围

2026-12-20 经用户同意启动，使用已有本地净值仓库和场外模拟交易引擎。

- [x] 单个持久化账户，首次初始化可配置 Cash、Buy and Hold 或 Fixed DCA。
- [x] 每日单次 CLI 执行，显式提供规则、时点及估值日期。
- [x] 每日事务、稳定订单 ID、同日幂等及跨进程定投计数恢复。
- [x] 数据缺失暂停新信号，非开放日不增加定投次数。
- [x] 每日快照、订单原因、完整账户状态及 JSON 日报。
- [x] 离线验证并发重复调用、订单提交后中断回滚及导出失败重试。
- [x] 配置化 systemd 调度与采集、完整性检查联动。
- [x] 唯一日常实际数据模拟账户初始化，手动与 systemd 重跑验证。
- [x] 暂停、失败及中断审计、SSD 挂载与容量检查、耗时记录及轮转应用日志。
- [ ] 实际数据账户连续 7 天运行观察。
- [ ] 外部失败通知及长期容量告警。
- [ ] 备份与恢复演练（按用户要求 DEFERRED，不属于本轮交付）。
- [x] Raspberry Pi ARM64 最小日频入口离线验证（218 项全量测试通过，实际账户连续观察仍待完成）。

使用方法和边界见 [P5 单账户每日模拟投资](docs/simulation/phase5-paper-trading.md)。当前通过 timer 唤起 oneshot 服务，任务间不常驻，不标记 P5 连续运行验收通过。

## Acceptance Criteria

- 单个模拟账户能够持续运行，不接入额外账户。
- 每个交易日自动生成账户记录。
- 重启服务不会导致重复交易。
- 所有模拟交易均可追溯。
- 估算净值与实际净值明确区分。
- 形成连续运行观察报告。

---

# Phase 6 — Web Dashboard

## Objective

提供统一的个人金融数据及投资研究界面。

## 6.1 Overview

- [ ] 总资产。
- [ ] 今日收益。
- [ ] 历史收益曲线。
- [ ] 资产配置。
- [ ] 当前持仓。
- [ ] 风险指标。
- [ ] 数据更新时间。
- [ ] 服务运行状态。

## 6.2 Fund Explorer

- [ ] 基金搜索。
- [ ] 基金基本信息。
- [ ] 历史净值曲线。
- [ ] 历史最大回撤。
- [ ] 基金费率。
- [ ] 基金持仓。
- [ ] 基金经理。
- [ ] 同类基金比较。
- [ ] 基金收藏及观察列表。

## 6.3 Market Dashboard

- [ ] 主要指数行情。
- [ ] 市场估值。
- [ ] 行业表现。
- [ ] 黄金及汇率。
- [ ] 海外市场。
- [ ] 宏观经济指标。

## 6.4 Strategy Center

- [ ] 策略列表。
- [ ] 策略参数。
- [ ] 回测任务。
- [ ] 策略收益比较。
- [ ] 模拟账户管理。
- [ ] 策略运行日志。
- [ ] 历史信号记录。

## 6.5 System Management

- [ ] 数据源状态。
- [ ] 采集任务管理。
- [ ] CPU 使用率。
- [ ] 内存占用。
- [ ] 磁盘占用。
- [ ] 最近错误日志。
- [ ] 数据备份状态。

## Acceptance Criteria

- 支持桌面及手机浏览。
- 可以查看基金历史数据。
- 可以查看模拟账户和策略表现。
- 可以识别过期数据和异常状态。
- 模拟数据与真实持仓明确区分。

---

# Phase 7 — AI Research System

## Objective

评估大语言模型对基金投资研究的实际贡献。

## 7.1 AI Provider

- [x] 设计轻量 LLM Provider 接口，支持 Responses 与 Chat Completions 协议配置。
- [x] 每日日报 AI 解读的离线流程、结构化输出和用量持久化。
- [ ] 配置实际第三方端点与模型并执行受控连接验证。
- [ ] 验证可用模型。
- [x] 端点、模型名、协议和 JSON Schema 能力可配置。
- [x] 每业务日输入摘要去重与结果缓存。
- [x] 支持结构化输出并本地验证。
- [ ] 费用预算及月度硬停止。用户暂时没有设定费用上限。
- [x] 记录供应商返回的 Token 使用量。
- [x] 支持超时及原始日报降级。

## 7.2 Financial Analysis

- [ ] 每日市场总结。
- [ ] 财经新闻分类。
- [ ] 政策事件提取。
- [ ] 新闻情绪分析。
- [ ] 基金公告总结。
- [ ] 基金表现解释。
- [ ] 投资组合风险说明。

## 7.3 Strategy Research

- [ ] AI 提出候选策略。
- [ ] 生成结构化策略描述。
- [ ] 生成策略代码。
- [ ] 在隔离环境中运行测试。
- [ ] 执行历史回测。
- [ ] 执行样本外验证。
- [ ] 生成策略研究报告。
- [ ] 保存失败实验及原因。

## 7.4 AI Effectiveness Experiment

建立以下对照组。

| Group | Method |
| --- | --- |
| A | 固定金额定投 |
| B | 传统量化策略 |
| C | 机器学习策略 |
| D | 传统量化策略 + AI信息分析 |
| E | AI提出的候选策略 |

重点研究：

- AI 是否提高样本外收益？
- AI 是否降低最大回撤？
- AI 是否减少无效交易？
- AI 是否在交易成本后仍有贡献？
- AI 服务成本是否超过新增收益？
- AI 分析是否具有一致性及可复现性？

## Acceptance Criteria

- AI 输出能够追溯至原始数据。
- AI 不直接修改账户及交易记录。
- AI 不可绕过风险限制。
- AI 调用成本可统计及限制。
- 禁用 AI 后核心功能仍可运行。
- 能够比较启用和禁用 AI 时的策略表现。

---

# Phase 8 — Reporting and Notification

## Objective

减少用户每日查看和管理系统的时间。

## 8.1 Daily Report

每日市场报告包含：

- 市场概况。
- 主要指数表现。
- 当前基金持仓。
- 估算收益。
- 投资组合风险。
- 各策略信号。
- 模拟调整结果。
- 交易费用影响。
- 风险提示。
- 数据截止时间及完整性。

## 8.2 Weekly Report

每周报告包含：

- 周度收益。
- 基准比较。
- 策略排名。
- 最大回撤变化。
- 交易费用。
- AI 分析表现。
- 数据源稳定性。
- 下周需要关注的事件。

## 8.3 Notification Channels

- [x] 飞书企业自建应用长连接与独立 systemd 服务，群聊和私聊共用只读命令。
- [x] 本地受限凭证、单使用者绑定、持久化去重队列、有限重试与脱敏轮转日志。
- [ ] 飞书后台事件及权限发布、实际群聊和私聊消息收发验收。
- [x] 飞书主动模拟日报，目标群配置、同日去重及有限发送重试。
- [x] 用户确认飞书群已收到实际自动日报推送。
- [ ] 飞书失败通知。
- [ ] Web Dashboard。
- [ ] Email。
- [ ] 微信兼容通知服务。
- [ ] ChatGPT dot 接入可行性验证。
- [ ] MCP 或其他受控工具接口。

通知渠道应按实际可用性选择。

默认不启用任何需要额外付费的渠道。

## 8.4 Risk Alerts

- [ ] 数据源失效。
- [ ] 基金净值异常。
- [ ] 基金暂停申购或赎回。
- [ ] 持仓集中度过高。
- [ ] 回撤超过配置阈值。
- [ ] 短期赎回费用预警。
- [ ] 系统运行异常。
- [ ] 磁盘容量不足。

## Acceptance Criteria

- 能够按时生成每日及每周报告。
- 报告中的数值与数据库一致。
- 通知失败不影响核心任务。
- 数据不完整时明确提示用户。
- 历史报告可查询及追溯。

---

# Phase 9 — Raspberry Pi Deployment

## Objective

将系统部署到 Raspberry Pi 5，并长期稳定运行。

## 9.1 Deployment

- [x] 验证当前核心、dev、research 和 analytics ARM64 依赖（xalpha 未安装）。
- [x] 确认原生 uv 虚拟环境部署路线，后续使用 systemd。
- [x] 配置并启用 systemd 服务与定时器。
- [ ] 创建 Dockerfile（可选容器路线，DEFERRED）。
- [ ] 创建 compose.yaml（可选容器路线，DEFERRED）。
- [x] 配置 SSD 持久化存储及启动挂载检查。
- [x] 配置 timer 开机启动（尚未进行整机重启实测）。
- [x] 配置服务有限重试及进程中断状态恢复。
- [x] 配置数据完整性、运行状态和最低剩余容量检查。
- [x] 配置应用日志轮转（systemd 简短输出保留于 SSD）。
- [x] 配置 CPU、内存、任务数和运行超时限制。
- [ ] 配置安全远程访问。

## 9.2 Data Protection

备份与恢复按 2026-12-20 用户要求暂缓，不作为本轮单账户自动运行交付的前置条件。

- [ ] 每日增量备份。
- [ ] 定期完整备份。
- [ ] 备份保留策略。
- [ ] 数据恢复验证。
- [ ] 数据库完整性检查。
- [ ] 磁盘空间告警。

## 9.3 Reliability Testing

- [ ] 网络断开。
- [ ] 数据源超时。
- [ ] 服务异常退出。
- [ ] 设备重启。
- [ ] 数据库连接异常。
- [ ] 重复调度。
- [ ] 磁盘空间不足。
- [ ] AI 服务不可用。
- [ ] 历史任务补偿。

## Initial Performance Targets

以下为初始工程目标，允许根据实测结果调整。

| Metric | Target |
| --- | --- |
| Idle Memory | < 2 GB |
| Normal Peak Memory | < 6 GB |
| Idle CPU | < 10% |
| Daily Report Generation | < 5 min |
| Data Collection Success | >= 99% |
| Initial Stability Test | 7 days |
| Extended Stability Test | 30 days |

## Acceptance Criteria

- 在树莓派原生 ARM64 环境运行。
- 能够自动恢复异常退出的服务。
- 能够在设备重启后继续工作。
- 不会丢失已确认的模拟账户记录。
- 恢复备份工作后完成至少一次实际备份恢复测试，本轮暂缓。
- 连续稳定运行并形成监控记录。

---

# Phase 10 — Long-Term Evaluation

## Objective

持续评估系统稳定性及投资研究价值。

## Evaluation Milestones

| Duration | Objective |
| --- | --- |
| 7 days | 验证服务稳定性 |
| 30 days | 验证数据质量与报告准确性 |
| 90 days | 初步比较模拟策略 |
| 180 days | 分析策略稳定性 |
| 365 days | 形成年度研究报告 |

时间长度仅作为评估节点，不能单独证明策略有效。

## Research Questions

- 普通定投是否优于复杂量化策略？
- 估值定投是否可以降低长期持仓成本？
- AI 是否改善投资分析结果？
- 14:40 的盘中决策是否优于前一晚决策？
- 不同定投周期是否产生显著差异？
- 基金轮动是否能够覆盖交易费用？
- 小资金规模对策略收益有什么影响？
- 不同市场环境下策略是否稳定？
- 是否有必要购买付费金融数据？

---

# Phase 11 — Future Research

Priority: P2 / P3

以下内容纳入长期候选需求。

- [ ] Qlib 集成。
- [ ] LightGBM 收益预测。
- [ ] 基金风格漂移检测。
- [ ] 基金持仓穿透分析。
- [ ] 多资产相关性网络。
- [ ] 宏观经济周期识别。
- [ ] 自适应资产配置。
- [ ] 市场状态识别。
- [ ] 贝叶斯策略优化。
- [ ] 蒙特卡洛资产模拟。
- [ ] 多智能体研究系统。
- [ ] 本地金融知识库。
- [ ] 财经新闻 RAG。
- [ ] 自然语言查询数据库。
- [ ] 策略自动生成及审核。
- [ ] 多设备分布式回测。
- [ ] 个人财务及现金流管理。

上述功能不得阻塞基础数据平台和核心模拟系统开发。

---

## 5. Initial MVP

第一版最小可用产品定义为 v0.1.0。

必须实现：

- [ ] 自动获取不少于5只代表性场外基金的历史净值。
- [ ] 自动获取对应的主要指数行情。
- [ ] 支持本地数据库及增量更新。
- [ ] 支持指定时间点的数据查询。
- [ ] 支持固定金额定投。
- [ ] 支持至少一种动态投资策略。
- [ ] 支持1,000元模拟账户。
- [ ] 支持基本申购赎回费用计算。
- [ ] 支持申购确认及赎回到账延迟。
- [ ] 支持策略收益比较。
- [ ] 支持每日自动运行。
- [ ] 支持导出每日分析报告。
- [ ] 提供简单的可视化界面。
- [ ] 在树莓派上完成基本运行验证。

MVP 不强制依赖：

- 大语言模型。
- 商业金融数据库。
- 复杂机器学习模型。
- 完整前后端分离开发。
- 真实账户自动交易。
- ChatGPT dot 集成。

---

## 6. Version Roadmap

| Version | Target |
| --- | --- |
| v0.0.1 | 数据源及框架验证 |
| v0.0.2 | 单基金完整模拟流程 |
| v0.0.3 | 本地数据库及每日采集 |
| v0.0.4 | 基金交易模拟引擎 |
| v0.0.5 | 多策略回测 |
| v0.1.0 | 第一版完整MVP |
| v0.2.0 | 持续模拟投资及Web控制台 |
| v0.3.0 | AI辅助分析 |
| v0.4.0 | 自动化报告及自然语言交互 |
| v0.5.0 | 多策略研究平台 |
| v1.0.0 | 长期稳定运行的个人理财研究系统 |

---

## 7. Budget Constraints

初始预算原则：

| Item | Target |
| --- | --- |
| Hardware | 使用现有树莓派 |
| Operating System | 0 CNY |
| Development Tools | 优先使用现有工具 |
| Financial Data | 0 CNY/month |
| Database | 0 CNY/month |
| Cloud Server | 0 CNY/month |
| AI API | 默认关闭，预算待确认 |
| Notification Service | 优先免费方案 |

所有持续性成本应单独记录。

系统应能够统计：

- AI API 消耗。
- 数据服务费用。
- 服务器费用。
- 软件订阅增量费用。
- 基金交易费用。
- 系统运行成本。

---

## 8. Open Questions

以下问题尚未确定，不得视为已完成决策。

- [ ] Raspberry Pi 当前操作系统及存储配置。
- [ ] 是否使用独立 SSD。
- [ ] 最终选择的基金数据提供商。
- [ ] xalpha 的维护状态及实际兼容性。
- [ ] CJQuant 的回测准确性及实际兼容性。
- [ ] 是否需要自研基金交易模拟引擎。
- [ ] 是否需要购买付费数据。
- [ ] 用户未来每月新增投资金额。
- [ ] 用户最大可接受回撤。
- [ ] 用户闲钱的预计使用期限。
- [ ] AI API 预算。
- [ ] ChatGPT dot 的具体集成方式。
- [ ] 手机消息通知渠道。
- [ ] 是否需要公网访问。

未确定事项仅在实际阻塞相关功能时向用户询问。

---

## 9. Current Sprint

### Phase 5 — Continuous Paper Trading

Phase 2 日频基础链路、Phase 3 模拟引擎及 Phase 4 场外基金回放已完成各自已记录的离线验证。P4 已修复 XIRR、外部现金流及首次费用下的绩效计算，补齐比较输入检查、策略副本隔离和本地 JSON 报告保存。详见 [P4 验收复核](docs/strategies/phase4-readiness.md)。

已制定 [P4 修正计划](docs/strategies/phase4-correction-plan.md)，三个步骤已经完成离线验证。2026-12-20 用户同意启动 P5 最小日频范围，当前进入 P5 IN PROGRESS。日频入口、恢复机制、可配置调度与数据完整性检查均已实现，唯一实际数据模拟账户已在树莓派部署，下一步持续观察实际日频运行。备份恢复按用户要求暂缓。参数搜索、场外新增资金和完整再平衡继续保留待办，P4 整体仍为 IN PROGRESS。

新增 [P4 研究验证记录](docs/strategies/phase4-research-validation.md)，完成固定 synthetic 输入的现金流、未来数据、样本外、滚动窗口、参数敏感性、市场阶段、费用和初始资金验证。生产级参数搜索、真实市场样本外验证和场外新增资金仍需独立开发与验证。

以下 Sprint 0 记录保留为历史计划，实际结果参见后续开发日志。

### Sprint 0 — Validate Before Building

Status: Pending

当前最重要的任务：

- [x] S0-01: 初始化开发环境。
- [x] S0-02: 验证 AKShare 基金数据接口。
- [x] S0-03: 验证 xalpha 核心功能（已知 scheduled 现金流限制已记录）。
- [ ] S0-04: 验证 CJQuant 核心功能。
- [x] S0-05: 验证 DuckDB 和 Parquet。
- [x] S0-06: 获取一只基金的历史净值。
- [x] S0-07: 实现最小定投回测。
- [x] S0-08: 验证模拟结果。
- [ ] S0-09: 验证 ARM64 兼容性。
- [x] S0-10: 输出技术选型报告。
- [ ] S0-11: 尽早启动每日数据归档。

当前目标是完成第一条真实可运行的基金数据与模拟投资流程。

---

## 10. Development Log

### 2026-12-19

Status: Planning

Completed:

- 明确项目目标。
- 明确主要投资对象为场外基金。
- 明确用户主要使用支付宝基金。
- 明确目标部署设备为 Raspberry Pi 5 8GB。
- 初步确定候选技术栈。
- 起草 AGENTS.md。
- 起草 PLAN.md。

Pending:

- 所有代码实现。
- 所有框架兼容性验证。
- 数据源实际测试。
- 生产环境部署。

Next Action:

完成项目骨架初始化。下一步在网络可用环境执行 `uv sync --group dev`，再开始 Phase 0 的数据源和基金回测框架验证。

### 2026-12-19 — Project Initialization

Completed:

- 建立 `src` 布局、基础配置、日志、路径管理和 CLI 入口。
- 配置 `pyproject.toml`、开发依赖组、可选研究依赖、pytest、Ruff 和 mypy。
- 添加离线项目测试样本、README、`.env.example`、配置模板和技术决策记录。
- 通过 Python 编译检查和离线 smoke test。

Known issues:

- 当前执行环境无法解析 pypi.org，uv 依赖同步和 `uv.lock` 生成尚未完成。
- 系统 Python 未预装 pytest、Ruff 和 mypy，因此尚未执行这些工具的实际命令。
- ARM64 兼容性和候选金融框架尚未验证。

### 2026-12-19 — Phase 0 Initial Checks

Completed:

- 锁文件解析出 100 个包，候选版本见 `uv.lock`。
- Python 3.12 下 Pydantic、pydantic-settings、Typer、Rich 核心依赖可导入。
- 新增 `docs/decisions/0002-phase-0-validation-status.md` 记录框架验证边界。

Blocked:

- DNS 无法解析 PyPI 和东方财富域名，候选依赖下载失败，外部数据接口不可达。
- 当前环境无法完成候选框架功能测试、AKShare 数据验证或实时数据采集。

### 2026-12-19 — Environment Sync and Validation

Completed:

- 依赖已通过 `uv sync --group dev` 同步，生成 `uv.lock`。
- pytest 3 项通过，Ruff lint/format 检查通过，mypy 检查通过。
- `fundpilot version` 和 `fundpilot init` 命令通过验证。

Note: 本环境需要设置 `UV_CACHE_DIR=/tmp/fundpilot-uv-cache` 才能避开只读的默认 uv 缓存目录。

---

## 11. Plan Maintenance

每次开发任务结束后更新本文件。

更新内容包括：

- 已完成任务。
- 当前开发阶段。
- 实际测试结果。
- 新发现的问题。
- 重要技术决策。
- 下一步任务。

不要删除历史失败记录。

当项目方向发生变化时，应保留变更原因。

AGENTS.md 保存长期开发原则。

PLAN.md 保存动态任务状态和项目路线。

### 2026-12-19 — Phase 0 Completed

- 完成 WSL/Python/uv 和核心研究依赖验证。
- AKShare 获取 110020 历史净值、累计净值、基金列表、状态、费率、沪深300日行情及交易日历。
- 新增可重复接口探测 `scripts/validate_phase0.py`、定投示例 `scripts/example_dca.py` 和离线框架验证 `scripts/validate_frameworks.py`。
- 新增 Decimal 定投 PoC 及 7 个边界测试。
- xalpha 的 `policy.scheduled` 在当前调用下只生成首笔现金流，已记录为限制，Phase 1 不依赖其交易引擎。
- CJQuant 未发布到 PyPI，且仓库为 GPL-3.0，暂不纳入依赖。
- ARM64、Raspberry Pi、Docker 和真实交易日历规则仍待目标设备验证。

下一步：进入 Phase 1 基础设施，优先实现存储层和数据归档任务。

### 2026-12-19 — Phase 1 Core Infrastructure

Completed:

- 配置改为 Pydantic Settings，支持 `.env` 和 `FUNDPILOT_` 环境变量，并校验业务时区与日志级别。
- 新增业务时钟、时区感知检查、路径穿越保护、统一异常层次和 `DataProvenance` 数据元信息模型。
- 改进日志配置和命名 logger。
- 增加 GitHub Actions CI，执行 pytest、Ruff 和 mypy。
- 新增配置、路径、时间和数据模型测试，全部离线通过。

Validation:

- `pytest`: 14 passed
- `ruff check .`: passed
- `ruff format --check .`: passed
- `mypy src`: passed

Known limitations:

- CI 尚未在远程 GitHub runner 实际执行，工作流文件已提交到工作区。
- 数据库 schema、Provider 接口和增量采集属于 Phase 2，尚未实现。

### 2026-12-19 — Phase 1 Completed

Completed:

- 完成配置、环境变量、日志、时间、异常、路径、数据模型、CLI 和版本管理。
- 新增 `ApplicationContext`，统一初始化配置、日志、数据目录和存储资源。
- 新增 SQLite 基础存储，支持 WAL、外键约束、健康检查、事务提交和回滚。
- CLI 支持 `version`、`init`、`config` 和 `doctor`。
- 新增 GitHub Actions 基础 CI。
- README 已补充安装后的 CLI 和验证命令。

Validation:

- `pytest`: 17 passed
- `ruff check .`: passed
- `ruff format --check .`: passed
- `mypy src`: passed
- `fundpilot config`: passed
- `fundpilot doctor`: passed

Known limitations:

- CI 尚未在远程 GitHub runner 实际执行。
- SQLite 和依赖尚未在 Raspberry Pi ARM64 实机验证。
- 业务金融数据表留待 Phase 2 设计。

Next Action:

进入 Phase 2，设计数据字典和统一 DataProvider 接口。


### 2026-12-19 — Phase 3 Fund Simulation Engine

#### 已完成工作

- 按用户指示完成 Phase 3，保留 Phase 2 尚未落地的状态，不将其标记为完成。
- 新增 simulation 模块，包含独立账户、可用现金、冻结资金、在途资金、分批持仓成本和每日资产快照。
- 实现申购赎回状态流转、截止时间及产品开放日、最低交易限制、日申购限额、暂停申赎、撤单和明确失败处理。
- 实现外扣法申购费用、渠道折扣、金额费率档位、固定费用、持有期赎回费用、FIFO/LIFO、不同份额类别及历史规则版本固定。
- 实现现金分红、分红应收款和无额外申购费的红利再投资。
- 使用 SQLite 原子事务和完整状态日志实现订单幂等、时序检查、历史重放、故障回滚和重启恢复。
- 修复 SQLiteStore 在非数据库异常及中断时未立即回滚的问题。
- 添加 synthetic 离线完整流程示例、使用说明和技术决策 0004。

#### 测试与验证

- Python 3.12.16 / Linux x86_64 环境，全量 pytest 为 80 passed，其中新增 63 项测试。
- simulation 模块语句覆盖率为 94%，费用模块语句覆盖率为 100%。
- `ruff check .`、`ruff format --check .`、`mypy src` 和 `git diff --check` 全部通过。
- 完整示例执行成功，重复执行同一数据库结果一致，重放状态与当前账户一致。
- SQLite 故障注入、进程提交前退出、KeyboardInterrupt、双连接并发及申赎阶段重启恢复均通过。
- 复现命令使用已同步的隔离环境，依次执行 `UV_CACHE_DIR=/tmp/fundpilot-uv-cache uv run --no-sync pytest --cov=fundpilot.simulation`、`uv run --no-sync ruff check .`、`uv run --no-sync ruff format --check .`、`uv run --no-sync mypy src`。当前环境执行所有 uv 命令时均设置 `UV_CACHE_DIR=/tmp/fundpilot-uv-cache`。

#### 已知限制

- Phase 2 的 Provider、真实产品规则和开放日采集尚未实现，当前通过显式输入契约运行。
- 业务验收使用 synthetic 样本，不代表实际投资收益或真实渠道一致性已验证。
- 拆分合并、基金转换、后端申购费、货币基金收益结转及额外出入金不在本阶段实现范围内。
- 完整状态日志随历史增长，需要在长期运行或大规模回测前评估资源成本。
- 尚未在 Raspberry Pi ARM64 或远程 GitHub CI runner 实际验证。

#### 下一阶段

先完成 Phase 2 数据平台与模拟引擎的对接，再推进 Phase 4 策略与回测。

### 2026-12-19 — Phase 2 日频数据基础链路

Completed:

- 新增配置化研究范围 `configs/universe.json`。
- 新增统一数据契约、Provider 接口、AKShare 日频适配器、来源健康记录和重试/限频/缓存策略。
- 新增 SQLite 日频数据仓储，保存任务、来源、版本、可用时间和质量事件。
- 实现幂等写入、重叠窗口增量、历史修订追踪、`as_of` 时点查询和来源冲突阻断。
- 实现重复、缺失日期、异常涨跌幅、空响应及非法数值检查，问题批次隔离。
- 新增 `fundpilot collect --universe configs/universe.json`。

Validation:

- `pytest`: 110 passed。
- `ruff check .`: passed。
- `ruff format --check .`: passed。
- `mypy src`: passed。
- 网络探测成功获取 110020 基金净值、sh000300 指数日线和交易日历各 14 条样本。

Known limitations:

- 盘中行情、日内快照、基金参考数据、分红/持仓、宏观和新闻数据尚未实现。基金当前费率和申赎状态已接入，历史费率变更仍待实现。
- AKShare 当前适配器对外部异常只返回受控失败，尚未提供不同供应商之间的完整字段交叉映射。
- 数据源授权、长期调度、断点续传和 Raspberry Pi ARM64 仍待验证。

Next Action:

补齐基金信息和费率规则表，再实现实际交易日历驱动的增量调度及盘中快照。

### 2026-12-19 — Phase 2 可验证项复核

验证结果：

- 完整离线测试 `pytest --cov=fundpilot`: 110 passed，总覆盖率 89%。
- `ruff check .`、`ruff format --check .` 和 `mypy src` 通过。
- 框架脚本验证 Parquet 往返、DuckDB 重开、QuantStats 指标和 PyPortfolioOpt 最小波动组合成功。
- 版本探测：AKShare 1.20.82、DuckDB 2.0.1、PyArrow 26.0.1、QuantStats 0.0.86、PyPortfolioOpt 1.6.0、xalpha 0.13.0。
- xalpha `policy.scheduled` 仍只记录一笔 `-100` 现金流，预期两笔 `-200` 未通过，保留为已知限制，未将其作为基金回测引擎采用依据。
- AKShare 公开接口复核成功：基金列表 30,973 行、基金基本信息 14 行、单位净值 4,208 行、累计净值 4,208 行、申赎状态 30,000 行、费率 4 行、沪深300 新浪日线 6,055 行、交易日历 8,797 行。
- 分红接口对 000001 返回 25 条、161725 返回 3 条，110020 返回空表，确认空表是样本差异。
- 东方财富分钟接口和备用日线在复核时触发 Push2 限流，未标记成功，也未继续重复请求。
- 使用真实公开数据完成 SQLite 采集，交易日截止到 2026-12-18 时三个任务均为质量评分 100 且可用。数据库保存基金净值 2,671 条、指数日线 2,663 条和交易日历 2,663 条。
- `fundpilot doctor`、DCA 示例和 Phase 3 模拟示例通过。
- 当前开发机为 x86_64，Python 3.12.16，uv 0.13.8。Docker 未安装，Raspberry Pi ARM64 未连接，因此这两项无法验证。

已知问题：

- 默认以当天日期采集时，周末或节假日无法仅依据“开放日列表”证明日期覆盖完整，命令会保守返回退出码 2。使用最近交易日，例如 `--end 2026-12-18`，可完成完整性验证。
- 公开数据接口的调用授权和长期稳定性仍需单独确认。

### 2026-12-19 — Phase 4 基准策略与最小回测

Completed:

- 新增 Strategy、StrategyContext、Signal 和 Price 契约，策略只输出意图，不直接修改账户。
- 新增显式 StrategyRegistry，支持策略 ID 和版本查找。
- 实现 S001 Cash、S002 Buy and Hold、S003 Fixed DCA、S004 Rebalance。
- 新增确定性回测引擎，支持历史时间点、初始资金、周期性现金流、投资频率、多个基金、交易费用、历史快照和交易原因。
- 新增累计盈亏、收益率、年化收益、最大回撤、年化波动、Sharpe、Sortino、XIRR 和 TWR 指标。
- 回测只向策略暴露 `available_at <= decision_at` 的价格，缺少持仓估值价格时拒绝完成，防止静默使用未来或过期数据。

Validation:

- `pytest`: 120 passed。
- `ruff check .`、`ruff format --check .` 和 `mypy src` 通过。
- 新增回测测试覆盖现金、买入持有、定投、再平衡、费用、外部现金流、时点可用性、策略注册、未来数据拒绝、数据转换和结果比较。

Known limitations:

- 当前回测使用日频价格和显式费用率，申购确认延迟、非交易日顺延、批次赎回费仍需接通 Phase 3 的产品规则和模拟引擎。
- 参数搜索、实验结果持久化和统一基准比较尚未实现。
- XIRR 在现金流没有稳定根或数值不收敛时返回 0.0，调用方应结合现金流检查。

Next Action:

接入 Phase 2 SQLite 日频数据和 Phase 3 产品规则，增加真实基金回测适配器，再实现基准比较和实验持久化。

### 2026-12-19 — 真实基金规则接入

Completed:

- 新增 AKShare 基金规则适配器，读取申购费率、赎回费率、申赎状态、购买起点、日累计限额和交易日历。
- 将规则转换为 `data_mode=actual` 的 `FundCalendar` 与 `ProductRules`，可直接传入 Phase 3 `SimulationEngine`。
- 申购费使用来源原始费率，不使用天天基金优惠费率作为支付宝费率。
- 赎回费率边界按来源的包含关系转换为持有日严格上界。
- 新增 `scripts/fetch_fund_rules.py` 和 `configs/funds/110020-timing.json`。

Validation:

- 离线测试：125 passed。
- 真实获取 110020 成功，交易日历覆盖 1990-12-19 至 2026-12-31，共 8,797 个开放日。
- 真实规则：购买起点 10 元，日累计限额 100,000,000,000 元，申购和赎回当前均开放。
- 申购费率：小于 100 万为 1.20%，100–500 万为 0.80%，500–1000 万为 0.20%，1000 万以上每笔 1000 元。
- 赎回费率：小于 7 天为 1.50%，7–364 天为 0.50%，365–729 天为 0.25%，730 天以上为 0。

Known limitations:

- 公开响应没有可靠提供确认天数、到账天数和截止时间，当前必须显式传入并记录为假设。
- 当前规则是抓取时点的快照，历史费率和历史申赎状态尚未版本化。


### 2026-12-20 — Phase 4 场外基金回放与交易模拟引擎对接

#### 已完成工作

- 按用户确认继续自研交易引擎路线，新增 `FundBacktestEngine`，统一调用已有订单、日历、冻结、费用和确认到账逻辑。
- 新增每日处理时点、显式估值日期、纯结算时点和完整结果导出契约。保留拒绝及期末未完成订单，不强制平仓。
- 新增 `MarketRepository.history` 及 NAV 加载器，保存并回放各修订的原始可用时间，成交净值匹配后固定版本。
- NAV 允许未知发布时间为空，保留获取时间及可用时间检查，不伪造历史发布时间。
- 新增 synthetic 完整示例、接口使用文档和技术决策 0006。

#### 验证结果

- 全量离线 `pytest` 为 146 passed，新增 21 项回放及数据对接测试。
- `ruff check .`、`ruff format --check .`、`mypy src` 全部通过。
- 场外基金回放适配器语句覆盖率为 100%。
- `scripts/example_fund_backtest.py` 执行成功，输出可解析 JSON，全部使用 synthetic 数据。
- `git diff --check` 通过。

#### 已知限制

- 新适配器仅支持初始资金、按金额申购及按份额赎回。外部新增资金、按金额赎回和固定权重再平衡资金计划尚未接入。
- 每个上海业务日期仅一个处理时点，订单确认和到账状态变化记录在该处理时点，不宣称已经实现盘中逐事件调度。
- 不自动调度分红拆分，不输出统一绩效指标和基准比较，不自动持久化实验。
- 已有真实历史净值缺少当时发布时间，当前规则仅为抓取快照，不能据此声称真实历史回测已经完成验证。
- 未进行 Raspberry Pi ARM64 实机及真实渠道端到端验证。

#### 下一步

实现统一回放报告与实验结果持久化，并补齐再平衡资金计划及外部现金流对接。继续积累实际可用时间和历史产品规则，保留 Phase 2 未完成项。


### 2026-12-20 — Phase 4 阶段验收复核

#### 本次工作

- 对照 P4 任务与六项验收标准审查已有实现，并运行全量离线检查。
- 新增 `docs/strategies/phase4-readiness.md`，记录问题重现、验收证据和修复顺序。
- 校正已实现但尚不正确的绩效任务状态，保留已有开发日志作为历史记录。
- 本次为验收复核，没有修改业务计算或交易实现，没有启动 P5 服务。

#### 验证结果

- `pytest --cov=fundpilot --cov-report=term-missing` 为 146 passed，总语句覆盖率 88%。
- `ruff check .`、`ruff format --check .` 和 `mypy src` 均通过。
- synthetic 场外回放示例执行成功，输出 JSON 可解析，期末模拟资产 148.53。
- 独立 synthetic 样例确认整年 10% 增长的 XIRR 错报为 0。
- 首次 1% 费用后价格不变时，TWR 和最大回撤均错报为 0。
- 价格下跌 50% 同时新增 100 元时，最大回撤错报为 0。
- `compare` 接受日期不同或现金流不同的结果。复用同一有状态定投实例会改变交易日期。

#### 阶段决定与限制

- P4 保持 IN PROGRESS，P5 保持 Pending，暂不满足用户提出的“没问题后进入 P5”条件。
- 参数搜索、实验持久化、统一场外绩效与基准报告、外部新增资金和再平衡执行仍待补齐。
- 真实历史可用时间、历史规则、Raspberry Pi ARM64 和长期运行仍未完成验证。
- 下一步先修复绩效及比较约束，补齐 P4 验收后再进入持续模拟投资。

### 2026-12-20 — P4 修正计划制定

- 新增 `docs/strategies/phase4-correction-plan.md`，列明三个实施步骤、涉及模块、固定验收样例与完成检查。
- 本轮范围为绩效正确性、公平比较与策略状态隔离、最小 JSON 报告保存，沿用现有模块与依赖。
- 参数搜索、场外新增资金、完整再平衡及研究验证继续保留待办，不标记完成。
- 提出修正验收后先启动 P5 最小日频范围的建议，P4 整体继续保持 IN PROGRESS，P5 当前仍为 Pending。
- 本次仅更新文档，没有实施修复或启动服务。全量离线 pytest 为 146 passed，文档相对链接检查及 `git diff --check` 通过。
- 下一步从绩效回归测试和修正开始，按三个步骤分别验收。


### 2026-12-20 — P4 复核缺陷修复

#### 完成工作

- 修正 XIRR 投资者现金流符号，采用有界次数的 log(1+r) 区间求根，失败输出空值和原因。
- 简化引擎先估值、再入金、再交易，保留入金前资产。TWR 与回撤计入首次费用，回撤同时观察交易前峰值。
- 年化收益按 TWR 和实际天数计算。风险指标要求调用方显式提供本次范围完整交易日列表，样本不足、零分母与无法核验的频率不填零。
- `compare` 核验时间、入金、完整市场输入、费用、投资范围和模式，拒绝缺少输入信息的旧结果。
- 两个引擎使用独立策略副本，不改变调用方计数。调用方应传入尚未执行的实例，持续运行的状态恢复仍属 P5。
- 场外回放复用统一绩效，新增显式 `save_report`，保存实际输入、规则及数据版本、可用时间、假设、业务结果、比较和保存时的 Git 版本及 dirty 状态。
- 保持原先允许的 100% 费用边界，允许费用完全消耗申购额时记录零确认份额，其余零份额交易仍拒绝。

#### 验证与限制

- 先增加缺陷回归，原实现出现 5 项失败，修复后通过。最终完整验证结果见复核文档的最新修复记录。
- 验证 Cash、Buy and Hold、Fixed DCA 的同条件比较，两个引擎的策略复用及 JSON 输入重建后结果一致。
- 入金只接受已有决策时点，风险年化新增完整交易日历输入要求，指标类型允许空值。这些接口兼容性变化已写入使用文档。
- 不增加依赖，不访问外网或生产数据库。报告使用完整输入标识数据，未补造供应商未提供的来源版本和发布时间。
- 参数搜索、样本外及滚动验证、场外新增资金与完整再平衡、真实渠道和 ARM64 实机继续待办。P4 仍为 IN PROGRESS，P5 保持 Pending。

#### 下一步

独立推进场外现金流与再平衡资金计划，以及 P4 研究验证。是否调整 P5 准入范围仍待用户决定，本次没有启动 P5。


### 2026-12-20 — 继续验证非树莓派范围

#### 完成工作

- 运行 `scripts/validate_frameworks.py`，AKShare、DuckDB、PyArrow、QuantStats、PyPortfolioOpt 的导入和最小功能验证通过。
- 运行 `scripts/validate_phase4_research.py`，完成固定 synthetic 输入的现金流一致性、未来数据保护、样本外、滚动窗口、参数敏感性、市场阶段、交易成本和初始资金验证。
- 对本地 SQLite 真实采集库执行完整性检查。基金 110020 有 2,671 条净值，沪深300 有 2,663 条日线，交易日历有 2,663 条记录，三类数据均无重复主键。
- 运行 `fundpilot doctor`、定投示例、模拟示例和场外回放示例，结果通过，示例 JSON 可解析。
- 重试指数分钟行情接口。当前环境 DNS 无法解析东方财富域名，本次没有产生新的成功证据。

#### 未完成或受阻

- Docker 未安装，Docker 验证无法在当前开发机完成。
- 东方财富分钟接口受 DNS/网络限制，授权范围仍需要来源条款核对。
- xalpha 定投示例仍只记录一笔现金流，CJQuant 未纳入依赖。两项限制保持原记录。
- 数据库中保留两条 `calendar_unavailable` 质量事件。历史采集没有把日期完整性失败解释为完整通过，后续需使用覆盖到结束日期的交易日历重新采集。
- 研究脚本只验证固定 synthetic 流程，尚未实现生产级参数搜索器、真实市场样本外验证或多重比较校正。
- 树莓派操作系统、ARM64、Docker on ARM64、磁盘和长期运行验证按用户要求保留未执行。

### 2026-12-20 — 受控分钟接口重试

- 在受控网络权限下单次重试东方财富分钟行情接口。
- Push2 服务器主动断开连接，AKShare 识别为临时限流。没有继续请求，也没有把空响应视为行情数据。
- 分钟行情仍保持未验证，下一次重试应在限流窗口充分结束后进行。

### 2026-12-20 — 启动 P5 最小日频模拟

#### 完成工作

- 经用户同意进入 P5 IN PROGRESS，P4 未完成研究项继续保留。
- 新增 `DailyPaperRunner` 与 `scripts/run_paper_day.py`，复用本地净值、显式规则和独立模拟账户，支持 Cash、Buy and Hold、Fixed DCA。
- 新增每日唯一完成记录、固定账户策略配置及跨进程定投计数恢复，非开放日不增加定投次数，缺少所需数据时暂停新信号。
- 将每日状态推进、订单、快照和数据库日报放入同一事务，验证重复与并发运行不会重复申购，中断后可以回滚重试。
- JSON 日报在数据库提交后导出，导出失败可从已保存报告恢复，拒绝覆盖不一致文件。
- 更新 README、P5 使用文档和技术决策 0007。

#### 测试与验证

- P5 新增 15 项离线测试，全量 `pytest --cov=fundpilot --cov-report=term-missing -q` 为 188 passed，总覆盖率 88%，日频运行器覆盖率 93%。
- `ruff check .`、`ruff format --check .`、`mypy src scripts/run_paper_day.py`、`uv lock --check --offline`、`compileall` 及 `git diff --check` 均通过。
- CLI 帮助及临时 synthetic 数据库的子进程重复执行验证通过。已有模拟示例、场外回放示例及 P4 synthetic 研究验证脚本通过，输出 JSON 可解析。
- README、PLAN 和 P5 文档中的相对链接检查通过。

#### 限制与下一步

- 本轮只运行隔离 synthetic 测试，未向实际采集库写入账户或模拟交易，没有新增外部依赖。
- 尚未启动常驻服务或自动任务，完整 P5 验收继续待办。下一步接入可配置调度与完整性检查，并建立隔离实际数据账户收集连续运行观察记录。
- 失败通知、备份恢复、容量监控、报告保留策略及暂停记录持久化待补齐。Raspberry Pi ARM64 按用户要求暂不验证。

### 2026-12-20 — Raspberry Pi ARM64 原生验证

#### 完成工作

- 确认 Raspberry Pi 5、aarch64、Debian 13.1、内存 7.9 GiB，项目位于 SSD，业务时区与 NTP 正常。单次温度 46.6℃，未报告降频。
- 按用户确认在 `/mnt/ssd/tools/uv` 安装 uv 0.14.0，缓存与临时文件分别放在 `/mnt/ssd/cache` 和 `/mnt/ssd/tmp`，未按用户分目录。早期项目内 bootstrap 缓存已清理。
- 使用系统 Python 3.13.5 创建 `.venv`，按既有锁文件安装 dev、research、analytics 共 86 个包，不修改系统 Python 或锁文件。下载成功，未触发取消代理重试。
- 框架脚本增加显式 `--skip-xalpha` 和环境信息，允许独立验证已安装的研究分析依赖，跳过项明确记录。
- 按用户偏好采用原生运行路线，Docker 为可选方案。已检查 Docker 与 Compose 版本和守护进程，没有运行容器或变更现有服务。
- 新增原生运行说明与技术决策 0008，校正框架状态表中沿用 AKShare 版本的错误记录。

#### 验证结果

- ARM64 全量 `pytest --cov=fundpilot --cov-report=term-missing -q` 为 188 passed，6.72 秒，总语句覆盖率 88%，P5 运行器覆盖率 93%。
- 收尾全量测试再次通过，`ruff check .`、`ruff format --check .`、`mypy src scripts/run_paper_day.py`、离线锁文件检查与 `git diff --check` 均通过，21 个本地文档链接有效。
- DuckDB 重开、Parquet 往返、QuantStats 指标和 PyPortfolioOpt 最小波动组合通过。
- synthetic 模拟示例、场外回放、P4 研究验证、P5 CLI 帮助及隔离数据库 doctor 通过，输出 JSON 可解析。
- 实际采集使用独立验证库，截至 2026-12-18 的基金净值、指数日线和开放日分别保存 2,671、2,663、2,663 条，三个任务质量评分均为 100。没有重复主键，SQLite `integrity_check` 为 `ok`。
- 相同结束日期再次采集时三类新增版本均为 0，质量评分保持 100，验证实机增量重跑幂等。
- 定投示例首次因缺少原开发机 CSV 而未执行，随后从本次实际净值验证库导出 CSV 后成功生成报告和收益曲线。示例为零费率模拟，不代表真实投资收益。
- 详细复现命令与本地证据位置见 `docs/deployment/raspberry-pi-native.md`。

#### 限制与下一步

- 本轮未建立持续运行的实际数据模拟账户，未注册 systemd 单元或自动任务，未修改用户 shell 启动文件。
- xalpha、分钟行情、数据源授权、真实渠道一致性和连续运行仍未完成验证。历史净值的本次获取时间不代表历史发布时间。
- Docker 数据目录仍位于 SD 卡，本项目原生运行不依赖该目录，本轮未迁移或修改其他服务。
- P4 与 P5 保持 IN PROGRESS。下一阶段接入 systemd 调度、数据完整性检查、隔离实际数据账户，并补齐备份恢复与连续观察。

### 2026-12-20 — 单账户自动日频闭环与 systemd 部署

#### 完成工作

- 按用户要求将当前项目范围收敛为一个持久化模拟账户 `paper`，不开发多账户接入，备份恢复明确暂缓。
- 新增 `fundpilot.scheduler` 和 `configs/daily.json`，串行完成真实公开规则与日历获取、增量采集、完整性检查、账户推进和日报导出，不新增依赖。
- 保存规则快照、采集质量及来源健康、任务耗时与容量记录。缺失或异常数据暂停整次推进，历史缺口可重新补数，不补发停机期间的交易信号。
- 增加覆盖全流程的文件锁、配置与账户原子初始化、任务完成与暂停审计、中断识别和日报导出恢复。同日后续运行复用首次成功报告，不重复提交订单。
- 新增 systemd 单元生成脚本，已安装启用唯一正式 timer。普通用户执行，SSD 挂载与容量检查、只读保护、内存及 CPU 限制、有限重试、轮转应用日志均已配置，任务间无 FundPilot 常驻进程。
- 默认部署采用现有研究基金 110020，模拟初始资金 1,000 CNY，每 5 个成功开放日定投 100 CNY。确认 T+1、到账 T+3 与 15:00 截止仍为显式研究假设，公开原费率不代表支付宝实际渠道费率，未操作真实资金。
- 更新单账户说明、原生部署文档、README、AGENTS 和技术决策 0009。

#### 测试与验证

- 新增 30 项隔离离线测试，全量 218 passed，7.06 秒，总覆盖率 89%。覆盖暂停重试、跨日推进、同日复用、原子回滚、额外账户拒绝、配置绑定、路径逃逸、缺口补数和退出码。
- Ruff 检查与格式、mypy 48 个源文件、离线锁文件检查、systemd 单元检查及 Git 空白检查通过。
- 实际公开数据完整闭环通过，基金净值、指数和日历分别 2,671、2,663、2,663 条，质量评分均为 100。正式数据库仅一个模拟账户，完整性检查通过。
- 受限 systemd 服务独立冷启动验证约 9.93 秒通过，验证数据保留在隔离目录。正式服务同日重跑及临时两秒 timer 触发均成功，没有重复决策或订单。临时服务和 timer 已清理。
- 正式 timer 已 enabled，计划每日上海时间 21:00 至 23:30 每半小时尝试一次。验证当天是周末，估值日为 2026-12-18，账户模拟现金 1,000 CNY，尚无订单。

#### 限制与下一步

- 连续观察刚开始，未完成实际工作日订单链路、整机重启和连续 7 天验收，P5 与 P9 保持 IN PROGRESS。
- 外部失败通知、长期报告与日志保留策略、容量告警、账户策略配置迁移及真实渠道规则复核仍待完成。应用日志已有大小轮转，systemd 简短输出保存在 SSD。
- 本轮不实现备份恢复，不添加第二个日常账户。研究接口保留旧账户标识以读取历史数据及隔离测试。
- 测试与运行证据见 `data/reports/validation/daily-pipeline/`，实际冷启动证据见 `data/database/daily-service-validation/reports/paper/`。金融数据和报告不纳入 Git。

### 2026-12-20 — SSD 输出路径与临时文件规范

- [x] 在 AGENTS.md 第 3.5 至 3.7 节记录本机 SSD 仓库、uv、缓存、临时文件和数据目录，沿用单用户无额外用户名层级的布局。
- [x] 明确日常数据库、规则快照、报告、日志、验证数据和 systemd 生成文件的用途与保留要求，记录早期临时目录已清理及既有验证数据仍保留的位置。
- [x] 补充交互 shell 环境、pytest 缓存及覆盖率输出命令、独立临时工作目录生命周期和按任务清理规则，区分 shell 与 systemd 配置。
- [x] 核对配置和实际目录，检查新增 Bash 片段语法、文档相对链接和 Git 空白。

本次仅修改 AGENTS.md 和本计划，不清理或移动现有数据，不修改 shell 启动文件、systemd 服务及应用配置，不执行安装或业务任务。未重跑应用测试，后续命令按新约定显式配置输出路径。备份恢复继续暂缓。


### 2026-12-20 — 飞书应用机器人最小接入

#### 完成工作

- 经用户授权配置已创建的企业自建应用，以官方 SDK 长连接接入，不开放公网端口。
- 群聊和私聊共用帮助、系统状态、最新日报、模拟持仓、本地基金净值查询命令。群聊需 @机器人，不区分功能。
- 新增单使用者一次性绑定、独立持久化消息队列、七天去重保留、发送有限重试及固定 UUID，SDK 回调只保存任务。
- 实际凭证与普通部署配置保存在 SSD 忽略目录，权限 0600，SDK 连接 URL 和完整异常不进入日志，不记录凭证或绑定码。
- 新增独立 systemd 常驻服务并启用开机启动，普通用户运行，日志轮转与资源限制已配置。没有修改原日频 timer 或金融账户。
- 新增可选依赖 feishu，锁定官方 lark-oapi 1.9.0，当前 ARM64/Python 3.13 实机安装、导入成功，许可证 MIT。SDK 带入 websockets<16 约束，虚拟环境使用 15.0.1。
- 更新 README、环境变量示例、配置示例、飞书部署文档和技术决策 0010。

#### 测试与验证

- 新增 23 项离线测试，全量 241 passed，7.50 秒，总语句覆盖率 87%。测试使用独立 mock/synthetic 事件和数据库，不写日常金融库。
- 首轮全量测试为 240 passed、1 failed。新持仓样例在截止时间后提交订单，却过早期待份额确认。修正样例至适用确认日后通过，未削弱业务规则。
- Ruff 检查及格式、mypy 54 个源文件和脚本、离线锁文件检查通过。
- 官方认证和机器人信息接口返回成功，识别到实际机器人名称。systemd 单元核验通过，普通用户常驻进程成功建立长连接。
- 服务重启后再次建立长连接，开机启动为 enabled，已有日频 timer 保持 enabled。8 个本地文档链接有效，Git 可见文件和飞书日志的凭证及绑定码扫描通过。
- 实际本地日报、状态与研究基金净值只读展示通过，数据日期、来源和模拟标识保留，未向外部 AI 发送数据。
- 详细测试日志和覆盖率保存在 data/reports/validation/feishu/，凭证及绑定码不纳入证据。

#### 限制与下一步

- 实际用户消息尚未到达，飞书后台事件订阅、权限发布及真实群聊/私聊回复仍待联调，不标记端到端通过。
- 本轮只读查询，AI、真实交易登记、卡片、主动日报及告警推送未实现。不读取支付宝、不执行真实交易。
- 采用独立只读接口读取既有报告及金融库，消息状态只写 feishu.sqlite3，不添加日常模拟账户。
- App Secret 已由用户发送至会话，建议在联调完成后于飞书后台轮换并更新本地文件。未自行重置应用凭证。
- 下一步完成实际消息收发验收，再接入明确目标会话的主动日报与告警。P5、P9 连续观察和备份恢复暂缓状态保持原安排。


### 2026-12-20 — 移除 OpenClaw 与重复飞书连接

#### 完成工作

- 按用户明确授权停止并禁用 OpenClaw 用户服务，离线卸载全局 openclaw 2026.5.5，禁用卸载脚本，保留 Node.js、NVM、npm 与 Codex。
- 删除 `/mnt/ssd/.openclaw` 和 `/home/smile/.openclaw` 全部数据，包括其中历史会话、工作区和配置。本轮未对这些目录保留备份。
- 删除 OpenClaw 用户服务、覆盖配置、服务备份和自启动链接，重载用户服务管理器。仅从 `.bashrc` 移除三行已经核对的 OpenClaw 配置。
- 不修改 FundPilot 应用实现、飞书凭证、金融数据或已有日频调度。不清理共享 npm 缓存或系统历史日志。

#### 验证结果

- 两处数据目录、OpenClaw 安装目录、命令入口、服务与覆盖文件均已不存在。系统级和用户级均未发现 OpenClaw 服务，运行进程为零，原服务 LoadState 为 not-found。
- `.bashrc` 语法检查通过，检查的 `.bashrc` 与 `.profile` 中不再存在 OpenClaw 引用。
- Node.js v22.22.1 正常，Codex 软件包仍在。FundPilot 飞书服务为 active/running/enabled，日频 timer 为 active/enabled。
- 日常金融数据库只读 quick_check 为 ok，系统状态、日报与基金 110020 三项本地只读查询通过，凭证权限保持 0600。
- 飞书数据库已存在一个绑定使用者及三条 done 回复，运行日志对应记录成功回复，确认真实消息收发已经发生。没有单独证明群聊和私聊各自均完成验收，不将其全部标记通过。
- 清理后全量离线 pytest 为 241 passed，4.83 秒，Git 空白检查通过。测试日志保存在本轮验证目录。
- 清理证据保存在 `data/reports/validation/openclaw-removal/result.json`，不包含凭证、个人消息或被删除数据的副本。

#### 限制与下一步

- 删除属于普通文件删除，不声明磁盘安全擦除或清除系统日志、共享包缓存中的所有历史痕迹。
- 飞书 SDK 曾记录一条固定脱敏警告，随后出现成功回复，未观察到持续故障。后续继续观察长连接并分别核验群聊与私聊。
- 本轮只进行环境清理，没有修改业务实现。下一步接入主动日报和失败通知，AI 和真实持仓登记仍待开发。

### 2026-12-20 — 飞书每日模拟日报推送实现

#### 完成工作

- 新增飞书日报发布器，复用已保存模拟日报格式，仅接受上海当天成功、实际数据类型和完整 paper 快照。
- 在独立飞书数据库记录每群每日 outbox 项，复用固定消息 UUID 和原正文，最多三次重试。发送状态不确定超过十分钟后停止重试，避免幂等窗口失效后重复外发。
- 新增可选 `daily_chat_id` 配置，未填写时主动推送关闭。更新飞书部署说明、README 与技术决策 0011。
- 为无目标配置编写隔离单元测试，覆盖成功去重、失败重试、过期、模拟数据筛除、服务重启恢复及报告格式。

#### 验证与待完成

- 项目全量 pytest 为 256 passed，Ruff 检查及格式通过，飞书通知模块 mypy 通过。对测试文件单独运行 mypy 会解析当前 NumPy stub 并遇到语法版本兼容错误，因此类型检查按既有源码范围运行。
- 检查到一个机器人已加入群聊，但目标会话来自既有消息记录，未据此授权私人模拟日报外发。自动审批拒绝向推断会话发送日报的服务重启。
- 用户明确授权向“龙总部”群发送每日模拟日报，本机 `daily_chat_id` 已设置为该群，凭证和配置文件仍为 `0600`。
- 重启既有服务时当前执行身份缺少 systemd 管理认证，未能由本会话加载代码。随后用户确认已收到群内自动推送，记录一次实际端到端投递成功。
- 下一步观察日频与消息服务连续运行 7 天，核对日报日期、群内消息数量及同日重跑没有重复推送。失败通知仍待开发。

### 2026-12-20 — AI 日报解读第一阶段

#### 完成工作

- 依据用户选择，新增每日模拟日报的可选 AI 解释并附加至飞书推送。外部模型只接收业务日期、数据类型、总资产、累计投入、模拟盈亏和买卖持有信号计数。
- 新增轻量 provider 协议，支持可配置的 OpenAI-compatible Responses 或 Chat Completions 完整 HTTPS URL、模型、JSON Schema 能力和 timeout。不引入 Agents SDK、第三方 SDK 或新依赖。
- 默认禁用，API URL、模型名与凭据均可留空。凭据文件计划为 `data/processed/ai/credentials.env`，密钥字段为 `AI_API_KEY`，权限要求 0600。本机配置已添加禁用占位配置，没有真实 API Key，也没有外发真实账户汇总。
- 响应限制为 700 output tokens，设置 `store=false`，校验结构化短输出。每个业务日只尝试一次，错误继续推送程序生成的日报。只记录摘要哈希、状态、模型名及 token 用量，不保存完整模型输入和原始响应。
- 用户选择 OpenAI-compatible 第三方接口，网址及密钥留空，费用上限暂不考虑。增加 API 保留政策待核验说明和技术决策 0012。

#### 验证与限制

- 使用固定 mock HTTP 响应和隔离 SQLite 测试覆盖两种协议、输入白名单、输出校验、故障降级、持久化去重、token 记录和密钥权限。
- 未访问真实第三方端点，没有建立 provider 兼容性或计费验证。AI 保持关闭，需填好端点、模型和受限凭据后再验证。
- 第一阶段是单次受控推理，不是带工具或循环的 Agent。等自然语言问答需要选择查询工具、多步编排、guardrails 或 sessions 时再评估 Agents SDK。
