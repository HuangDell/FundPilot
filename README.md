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
