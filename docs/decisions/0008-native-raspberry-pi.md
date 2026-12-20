# 0008 Raspberry Pi 原生部署与 SSD 目录

## 状态与背景

2026-12-20 采纳。用户确认已经切换至 Raspberry Pi，要求执行实机验证，并选择在 `/mnt/ssd` 下统一存放工具、缓存和临时文件，无需按用户分目录。用户同时提出直接原生运行。

## 决策

- 当前采用系统 Python 与项目 uv 虚拟环境，后续以 systemd 管理定时任务和服务。
- Docker 保留为可选部署方式，创建 Dockerfile 与 Compose 不作为当前原生部署的前置条件。不变更现有其他服务。
- uv 工具放在 `/mnt/ssd/tools/uv`，缓存放在 `/mnt/ssd/cache`，临时文件放在 `/mnt/ssd/tmp`，项目金融数据继续放在 SSD 上的项目 `data/`。
- 通过环境变量配置路径。文档中的具体挂载点属于本机配置，应用不据此硬编码设备名。
- 本轮安装 dev、research、analytics，暂不安装 xalpha。框架脚本新增显式跳过参数，输出记录 skipped，保留默认验证路径。
- 实际公开数据验证使用独立数据库，synthetic 测试与实际数据隔离。单次实机验证通过后仍保留连续运行验收。

## 验证与影响

Python 3.13.5 / ARM64 上 188 项测试通过，既有自研模拟与回放接口保持不变。公开日频采集成功，尚未启动 FundPilot 常驻服务或注册自动任务，也未配置 shell 启动文件。

详细结果与复现方式见 [原生运行说明](../deployment/raspberry-pi-native.md)。
