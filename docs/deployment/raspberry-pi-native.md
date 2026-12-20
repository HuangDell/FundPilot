# Raspberry Pi 原生运行与验证

## 部署路线

2026-12-20 按用户偏好采用 Raspberry Pi 原生 Python 与 uv 虚拟环境，使用 systemd 管理单账户日频服务及定时任务，Docker 保留为可选部署方式。`fundpilot-daily.timer` 已安装启用，任务间没有 FundPilot 常驻进程。实际连续运行观察刚开始。

## 本机目录

| 路径 | 用途 |
| --- | --- |
| `/mnt/ssd/repo/FundPilot` | 项目代码和 `.venv` |
| `/mnt/ssd/tools/uv` | uv 工具安装目录，不能按缓存清理 |
| `/mnt/ssd/cache` | uv、pip、绘图库及代码检查缓存 |
| `/mnt/ssd/tmp` | 安装、测试和示例的临时文件 |
| 项目 `data/` | 数据库、报告及其他项目数据 |

这些是本机已经核对的 SSD 路径。换设备时应调整环境变量，并先核对挂载状态。不要在 SSD 未挂载时创建同名目录继续运行。项目内安装早期生成的 `data/cache` 已清理。

在项目根目录执行以下环境设置。它们仅作用于当前 shell，本轮未修改用户 shell 启动文件。

```bash
export PATH="/mnt/ssd/tools/uv/bin:$PATH"
export XDG_CACHE_HOME=/mnt/ssd/cache
export UV_CACHE_DIR="$XDG_CACHE_HOME/uv"
export PIP_CACHE_DIR="$XDG_CACHE_HOME/pip"
export RUFF_CACHE_DIR="$XDG_CACHE_HOME/ruff"
export MYPY_CACHE_DIR="$XDG_CACHE_HOME/mypy"
export MPLCONFIGDIR="$XDG_CACHE_HOME/matplotlib"
export TMPDIR=/mnt/ssd/tmp
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1

mountpoint /mnt/ssd
findmnt -T "$PWD"
```

确认挂载检查成功后再安装或运行。当前 SSD 为 `/dev/sda1`、ext4，设备名只用于记录本次检查结果。

## 依赖与复现

本次通过系统 Python 3.13.5 创建项目 `.venv`，没有修改系统 Python 包。安装 86 个包，未修改 `uv.lock`。uv 0.14.0 安装于上述工具目录。下载成功，未触发取消代理重试。

```bash
uv sync --locked --group dev --extra research --extra analytics
uv run --no-sync pytest --cov=fundpilot --cov-report=term-missing -q \
  -o cache_dir=/mnt/ssd/cache/fundpilot-pytest
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy src scripts/run_paper_day.py scripts/render_daily_service.py
uv lock --check --offline
uv run --no-sync python scripts/validate_frameworks.py --skip-xalpha
uv run --no-sync python scripts/validate_phase4_research.py
uv run --no-sync python scripts/example_simulation.py
uv run --no-sync python scripts/example_fund_backtest.py
```

`--no-sync` 使用已经同步的环境，保留本次安装的可选依赖。xalpha 未安装，验证脚本通过显式参数将其记为 skipped。默认单元测试仍无需网络和可选研究依赖。

## 2026-12-20 实测

| 项目 | 结果 |
| --- | --- |
| 硬件与系统 | Raspberry Pi 5 Model B Rev 1.1，aarch64，Debian 13.1，内核 `6.12.47+rpt-rpi-2712` |
| 内存和磁盘 | 内存 7.9 GiB，检查时可用约 5.1 GiB，SSD 可用约 890 GiB |
| 时间 | Asia/Shanghai，NTP 已同步 |
| 温度与降频 | 单次检查 46.6℃，`get_throttled=0x0` |
| 离线测试 | 188 passed，6.72 秒，总语句覆盖率 88%，P5 日频运行器 93% |
| 静态与文档检查 | Ruff 检查与格式、mypy、离线锁文件检查、Git 空白检查均通过，21 个本地文档链接有效 |
| 框架功能 | DuckDB 2.0.1 重开、PyArrow 26.0.1 Parquet 往返、QuantStats 0.0.86 指标、PyPortfolioOpt 1.6.0 最小波动组合均通过 |
| 采集 | AKShare 1.20.82 获取实际基金净值、指数日线和交易日历成功 |
| 示例与健康 | synthetic 模拟和场外回放、P4 研究脚本、P5 CLI 帮助、隔离数据库 doctor 均通过 |

以上温度、可用资源和耗时是单次结果，尚无长期运行或资源峰值验收证据。

### 实际公开数据验证

验证库与未来日常运行库分开，路径为 `data/database/validation-raspberry-pi/actual/database/fundpilot.sqlite3`。没有向实际数据验证库写入模拟账户。采集使用现有研究范围与明确结束日期，避免把周末日历覆盖不足解释为成功。

```bash
FUNDPILOT_DATA_DIR=data/database/validation-raspberry-pi/actual \
  uv run --no-sync fundpilot collect --universe configs/universe.json \
  --end 2026-12-18 --timeout 30

uv run --no-sync python scripts/validate_data_archive.py \
  --database data/database/validation-raspberry-pi/actual/database/fundpilot.sqlite3
```

首次采集基金 110020 净值 2,671 条、沪深300 日线 2,663 条、开放日 2,663 条，均从 2016-01-04 开始，截至 2026-12-18，质量评分均为 100。三类数据没有重复主键，SQLite `integrity_check` 为 `ok`。

相同结束日期再次运行采集，三类新增版本均为 0，质量评分保持 100，实机增量重跑幂等检查通过。

将验证库中实际净值按日期导出为 `data/reports/validation/raspberry-pi/nav.csv` 后，定投示例通过并生成 CSV、PNG 和 JSON。示例采用零费率假设，仅用于验证流程。历史净值的本次获取时间不能当作历史时点的发布时间，不能据此声称真实历史策略回测已经验证。

本地日志与输出位于 `data/reports/validation/raspberry-pi/`，按项目规则不提交金融数据。原开发机的历史数据库和原始 CSV 未迁入，本次重新采集了验证数据。

## 单账户自动任务部署

当前使用 `configs/daily.json` 管理本机路径、资金、策略、产品假设和定时表达式。日常数据库为 `data/database/paper.sqlite3`，账户固定为 `paper`。首次初始化前核对这些参数，后续不能悄悄变更资金及策略条件。

生成和安装单元的可复现命令如下。安装只涉及两份小型系统配置与 timer 开机链接，金融数据、应用日志和临时文件保持在 SSD。

```bash
.venv/bin/python scripts/render_daily_service.py --config configs/daily.json
systemd-analyze verify data/processed/systemd/fundpilot-daily.service \
  data/processed/systemd/fundpilot-daily.timer

sudo install -m 0644 data/processed/systemd/fundpilot-daily.service \
  /etc/systemd/system/fundpilot-daily.service
sudo install -m 0644 data/processed/systemd/fundpilot-daily.timer \
  /etc/systemd/system/fundpilot-daily.timer
sudo systemctl daemon-reload
sudo systemctl start fundpilot-daily.service
sudo systemctl enable --now fundpilot-daily.timer
```

本轮已实际执行上述部署。服务以普通用户 `smile` 运行，默认每天上海时间 21:00 至 23:30 每半小时检查。修改 `on_calendar` 后重新生成、检查和安装单元，再执行 `sudo systemctl daemon-reload` 与 `sudo systemctl restart fundpilot-daily.timer`。

验证覆盖实际公开数据冷启动、唯一账户初始化、受限 systemd 服务完整采集及正式服务同日重复运行。冷启动隔离验证约 9.93 秒，三类数据质量评分均为 100。2026-12-20 是非开放日，账户仅保存 1,000 CNY 模拟资金快照，没有新订单。

正式 timer 已 enabled，首次计划触发为当日 21:00。另以临时两秒 timer 验证实际定时触发正式服务，19:33:18 启动并成功退出，已完成日的报告被复用，没有新增订单。临时 timer 和冷启动验证服务均已清理，当前只保留正式定时器。尚未验证整机重启和 7 天连续稳定运行。

本轮新增 30 项离线测试，最终全量测试为 218 passed，7.06 秒，总覆盖率 89%。Ruff 检查和格式、mypy 48 个源文件、离线锁文件及 systemd 单元检查均通过。本地测试和运行证据位于 `data/reports/validation/daily-pipeline/`，冷启动实际数据证据位于 `data/database/daily-service-validation/reports/paper/`。

状态与故障处理参见 [P5 单账户运行说明](../simulation/phase5-paper-trading.md)。

## 仍待完成

- 实际渠道产品时序与费率复核、连续观察、整机重启测试。
- 外部异常通知、长期日志与报告保留、容量告警。
- 自动备份与恢复演练按用户要求暂缓。
- 分钟行情、数据源授权核对、P4 既有研究待办。

Docker 28.5.1 和 Compose v2.40.2 已做版本及守护进程检查，本轮未运行容器、拉取镜像或修改已有服务。其数据目录 `/var/lib/docker` 位于 SD 卡，本项目当前原生部署不依赖该目录。
