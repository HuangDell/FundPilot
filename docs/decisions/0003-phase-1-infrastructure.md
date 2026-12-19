# 0003 Phase 1 基础设施决策

日期：2026-12-19

## 决策

- 使用 Pydantic Settings 读取 `.env` 和 `FUNDPILOT_` 环境变量。
- 所有业务时间必须带时区，默认业务时区为 `Asia/Shanghai`。
- 使用 SQLite 作为当前本地事务存储，数据库位于配置数据目录的 `database/fundpilot.sqlite3`。
- SQLite 启用外键约束和 WAL 模式，事务由 `SQLiteStore.transaction()` 显式管理。
- 数据来源元信息统一使用 `DataProvenance` 模型。
- CLI 保持轻量，提供 `version`、`init`、`config` 和 `doctor` 命令。
- 使用 GitHub Actions 执行 pytest、Ruff 和 mypy。

## 范围

SQLite 当前仅创建基础的 `schema_migrations` 和 `app_metadata` 表。基金、净值和采集任务表将在 Phase 2 按数据字典设计，避免在业务规则尚未确定时固化 schema。

## 已知限制

CI 工作流尚未在远程 runner 实际执行。SQLite 存储尚未在 Raspberry Pi ARM64 上验证。
