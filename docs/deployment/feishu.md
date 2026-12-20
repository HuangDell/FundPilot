# 飞书应用机器人

## 当前范围

企业自建应用通过官方 Python SDK 长连接接收消息，不需要公网端口或回调域名。
群聊与私聊共用只读命令和同一个绑定使用者。群聊通过 @机器人触发。
不接入真实持仓登记或交易操作。每日成功生成模拟日报后，会主动发到配置的一个飞书群。
命令只读取已有数据，不发起新的行情采集，不修改模拟账户。

## 飞书后台配置

1. 创建企业自建应用并启用机器人能力。
2. 开通 `im:message.p2p_msg:readonly`、`im:message.group_at_msg:readonly`、
   `im:message:send_as_bot`，以后台实际权限要求为准。
3. 启动本地服务，确认日志出现“飞书长连接已建立”。
4. 在事件与回调配置中选择长连接并订阅 `im.message.receive_v1`。
5. 创建并发布应用版本，完成组织审批，设置本人在可用范围内。
6. 私聊机器人，或把机器人加入测试群后 @机器人发送绑定命令。

配置顺序与排查依据见
[官方 Python SDK 文档](https://open.feishu.cn/document/server-side-sdk/python--sdk/handle-events)、
[接收消息事件](https://open.feishu.cn/document/server-docs/im-v1/message/events/receive)和
[回复消息接口](https://open.feishu.cn/document/server-docs/im-v1/message/reply)。

## 本地配置

先按 [AGENTS.md](../../AGENTS.md) 第 3.7 节检查 SSD 并设置交互环境。
依赖由项目锁文件管理，保留已有研究分析可选依赖。

```bash
uv sync --locked --group dev --extra research --extra analytics --extra feishu
```

普通配置示例在 `configs/feishu.example.json`。本机实际配置保存在
`data/processed/feishu/config.json`，凭证在
`data/processed/feishu/credentials.env`。两个文件权限均为 `0600`，不提交 Git。
配置路径全部位于 SSD，不包含用户目录或 SD 卡回退路径。
`daily_chat_id` 设置为用户明确指定且机器人已加入的目标群 `chat_id`。配置为 `null` 时不主动推送。
群聊 ID 由已接收的群消息事件中的 `chat_id` 提供，也可通过官方群信息接口核对。
目标群需由账户所有者确认，不能根据机器人收到过消息的会话自动选择。

## 可选 AI 日报解读

AI 默认关闭。设置 `daily_ai` 后，可配置兼容 OpenAI 协议的 HTTPS 完整端点、协议模式、模型及结构化 JSON 输出能力。完整示例见 `configs/feishu.example.json`。
URL 和模型名可以留空，凭据文件也可暂不存在，此时不会连接模型。

凭据保存在 `/mnt/ssd/repo/FundPilot/data/processed/ai/credentials.env`，文件权限必须为 `0600`，内容格式如下。

```dotenv
AI_API_KEY=REPLACE_WITH_PROVIDER_KEY
```

首次开发阶段不自动创建真实配置或 API Key。启用前需要核对服务商 API 条款、价格、数据保留策略，以及它是否兼容配置的端点和响应格式。Responses 请求发 `store=false`。Chat Completions 也请求不保存；第三方服务可能忽略此参数，其自身日志和滥用监测政策仍适用。开放 AI 前要确认自己的服务商设置。

每份上海业务日的模拟日报至多调用一次，模型响应最多 700 output tokens，失败不重试模型调用，原始程序日报照常推送。没有配置月度预算，账单取决于实际服务商定价。

外发白名单仅包括业务日期、实际或 synthetic 类型、总资产、累计投入、模拟盈亏和 BUY/SELL/HOLD 信号计数。不会发送基金代码、持仓份额、净值、策略原因、账户 ID 或规则假设。AI 只解释汇总信息，不提供数据库工具，不执行或建议交易。结果包含“非投资建议”标签，并列明观察及数据限制。Token 用量、模型名、调用时间、输入摘要哈希与结果状态保存在单独的 `data/database/ai.sqlite3`，不保存 API Key、模型原始响应或完整提示词。

当前适配器只做单次短调用，不实现 agent loop、工具调用或多步编排，故暂不引入 Agents SDK。未来要让模型在飞书自然语言查询中选择受限只读工具时，再单独评估 Agent runtime。

凭证文件需要以下字段。示例中的占位符必须替换为本机实际值。

```dotenv
FEISHU_APP_ID=cli_REPLACE_ME
FEISHU_APP_SECRET=REPLACE_ME
FEISHU_BOT_OPEN_ID=ou_REPLACE_ME
FEISHU_BIND_CODE=REPLACE_WITH_RANDOM_LOCAL_CODE
```

`FEISHU_BOT_OPEN_ID` 通过飞书机器人信息接口核对，不能拿 App ID 替代。
绑定码应使用本地随机生成的值，不写进源码、报告或日志。
凭证文件的配置值不进入 systemd 单元和进程启动参数。

## 首次绑定和命令

首次使用时发送 `绑定 <本地绑定码>`，群聊中需 @机器人。
绑定使用者的 open_id 保存到独立消息数据库，后续其他用户的消息不进入队列。
绑定命令只用于建立单使用者关系，群聊和私聊没有功能差异。
绑定码不写入消息数据库，完成绑定后其他用户不能用相同口令改绑。

| 命令 | 返回内容 |
| --- | --- |
| 帮助 | 已实现命令和边界 |
| 系统状态 | 最近一次已保存的日频任务状态及时间 |
| 最新日报 | 最近一次成功任务的模拟账户快照，最新任务未成功时明确提示 |
| 模拟持仓 | 同一模拟快照中的持仓、资产与现金 |
| 基金 110020 | 本地最新已采集单位净值、业务日期、来源和获取时间 |

报告和净值明确显示日期，系统状态只代表已保存结果。
基金代码保留前导零，不支持的基金不自动联网采集。
来源冲突时暂停展示净值。synthetic 样本保留类型标识。
模拟日报不表示支付宝账户或真实投资收益。

## systemd 部署和维护

```bash
uv run --no-sync python scripts/render_feishu_service.py \
  --config data/processed/feishu/config.json
systemd-analyze verify data/processed/systemd/fundpilot-feishu.service
sudo install -m 0644 data/processed/systemd/fundpilot-feishu.service \
  /etc/systemd/system/fundpilot-feishu.service
sudo systemctl daemon-reload
sudo systemctl enable --now fundpilot-feishu.service
systemctl status fundpilot-feishu.service
tail -n 30 data/logs/feishu.log
```

本机服务已经安装并启用开机启动。它不依赖 `fundpilot-daily.service`，也不修改
已有 timer。服务启动检查 SSD 挂载及可用空间，内存上限 512 MiB，CPU 上限一个核心。
SDK 默认连接日志可能包含带令牌的 URL，本项目将其转换成固定状态日志。
应用日志单文件上限 1 MiB，保留 3 个历史文件。服务标准输出和错误输出丢弃，
运行诊断保存在 SSD 应用日志，systemd 自身仍会记录少量必要服务状态元数据。

| 路径 | 用途 |
| --- | --- |
| `data/database/feishu.sqlite3` | 绑定使用者、去重状态、任务与回复 |
| `data/logs/feishu.log` | 脱敏轮转日志 |
| `data/logs/feishu.lock` | 防止同时运行多个实例，不可在运行中删除 |
| `data/reports/validation/feishu/` | 离线测试和部署验证证据 |

消息回调只校验并登记任务，独立 worker 处理查询和回复。
待发送队列默认上限 100 条，每条回复最多尝试 3 次，重试复用已保存文字与稳定 UUID。
重启恢复尚未完成的发送任务，已结束事件保留七天用于去重。
SDK/平台重复投递和网络不确定性仍可能影响显示，不能承诺外部接口严格恰好发送一次。
队列内保存命令及回复内容，权限受限，不写入金融数据库，不上传外部 AI。

主动日报只接受上海当天、状态为 completed、实际数据类型的 paper 模拟账户报告，
暂停、失败、过期、未来日期或 synthetic 报告均跳过。报告每个目标群和业务日最多进入待发
队列一次，飞书 UUID 用于重试去重。网络失败最多尝试三次，超过十分钟的不确定发送会停止自动重试，
以免在平台 UUID 去重窗口后造成重复消息。状态保存在同一个独立 `feishu.sqlite3` 数据库中，
与模拟账户数据库分开。主动群消息调用应用机器人发送权限。

轮换 Secret 时，在飞书后台重置后更新本地凭证文件中的 `FEISHU_APP_SECRET`，
保持 `0600` 权限，再重启服务。无需改动代码、App ID 或已绑定使用者。

```bash
sudo systemctl restart fundpilot-feishu.service
# 停止机器人，保留所有状态和原日频任务
sudo systemctl disable --now fundpilot-feishu.service
```

## 验证与已知限制

- Raspberry Pi ARM64 安装 `lark-oapi 1.9.0` 成功，许可证 MIT。
- SDK 使用纯 Python wheel，其依赖包含 ARM64 可安装的原生扩展，当前 Python 3.13 实机导入成功。
- 实际凭证认证、机器人能力查询与长连接建立成功。
- 服务重启后再次建立长连接，机器人与原日频 timer 的启用状态均已核对。
- 新增 23 项离线测试，全量 241 passed，总语句覆盖率 87%。
- Ruff、类型检查和离线锁文件检查通过，测试只使用隔离 mock/synthetic 输入。
- 已记录一个本人绑定及三条实际消息成功回复，基本消息链路已跑通。群聊与私聊尚未分别验收。
- 飞书自然语言 AI 问答、真实交易登记、消息卡片和失败告警尚未实现。用户已确认实际目标群收到自动日报，连续运行和整机重启仍待观察。


## OpenClaw 冲突清理记录

2026-12-20 确认本机 OpenClaw 用户服务也通过长连接接入同一飞书应用。
经用户明确授权已停止、禁用并移除该服务，卸载 OpenClaw，删除 SSD 和用户目录下
两处 `.openclaw` 状态目录及对应 shell 启动引用，未保留这些目录的备份。
Node.js、NVM、npm、Codex 和 FundPilot 配置与数据均保留。
当前未发现本机 OpenClaw 残留进程或 systemd 服务。
清理后 FundPilot 飞书服务和日频 timer 均正常启用，金融库只读检查通过。
共享软件包缓存和系统历史日志没有清空，不将普通删除描述为安全擦除。
