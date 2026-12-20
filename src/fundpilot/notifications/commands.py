"""群聊和私聊共用的只读命令，不触发交易或外部 AI。"""

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from fundpilot.ingestion.models import Observation
from fundpilot.scheduler.config import DailyConfig
from fundpilot.simulation.paper import PaperDayReport
from fundpilot.storage.market import timestamp

HELP = "\n".join(
    (
        "FundPilot 基金助手",
        "支持命令",
        "帮助",
        "系统状态",
        "最新日报",
        "模拟持仓",
        "基金 110020（查询本地已采集净值）",
        "当前仅提供只读查询，账户与收益均为模拟。",
        "AI 分析、真实持仓登记与自动买卖尚未接入。",
    )
)


def clean_text(text: str, mention_keys: tuple[str, ...]) -> str:
    """移除事件提供的机器人 mention 占位符，保留基金代码前导零。"""
    for key in mention_keys:
        text = text.replace(key, " ")
    return " ".join(text.split())


class ReadOnlyCommands:
    """读取已有报告与数据库，数据缺失或过期时显式提示。"""

    def __init__(self, config: DailyConfig):
        self.config = config

    def _pipeline(self) -> dict[str, object]:
        value = json.loads((self.config.report_dir / "pipeline-latest.json").read_text())
        if not isinstance(value, dict):
            raise ValueError("invalid pipeline report")
        return value

    def _report(self) -> PaperDayReport:
        pipeline = self._pipeline()
        if pipeline.get("status") != "completed":
            raise ValueError("latest pipeline is not completed")
        return PaperDayReport.model_validate(pipeline.get("report"))

    def execute(self, text: str) -> str:
        """运行只读命令，未知命令不交由 AI 或 shell 解释。"""
        try:
            if text in {"帮助", "help", "/help", "你好"}:
                return HELP
            if text in {"状态", "系统状态"}:
                value = self._pipeline()
                return "\n".join(
                    (
                        "FundPilot 日频任务状态",
                        f"最近尝试日期 {value.get('day', '未知')}",
                        f"最近任务状态 {value.get('status', '未知')}",
                        f"最近任务结束 {value.get('finished_at', '未知')}",
                        "以上为已保存状态，不代表此刻所有数据源可用。",
                    )
                )
            if text in {"日报", "最新日报", "持仓", "模拟持仓"}:
                report = self._report()
                snapshot = report.snapshot
                if snapshot is None:
                    raise ValueError("snapshot unavailable")
                lines = [
                    "FundPilot 模拟账户日报",
                    f"报告业务日 {report.day}",
                    f"账户快照时间 {report.at.isoformat()}",
                    f"行情数据类型 {report.data_mode}",
                    f"总资产 {snapshot.total_assets} CNY",
                    f"可用现金 {snapshot.available_cash} CNY",
                    f"冻结现金 {snapshot.frozen_cash} CNY",
                    f"在途资金 {snapshot.unsettled_cash} CNY",
                    f"累计模拟盈亏 {snapshot.profit} CNY",
                    f"本日信号数 {len(report.signals)}",
                ]
                for position in snapshot.positions:
                    lines.append(
                        f"基金 {position.fund_code}，份额 {position.shares}，"
                        f"净值日 {position.nav.day}"
                    )
                if not snapshot.positions:
                    lines.append("当前无已确认基金持仓。")
                lines.append("这是已保存的模拟结果，与支付宝实际账户无关。")
                lines.append("报告可能早于今天，请核对上述业务日。")
                return "\n".join(lines)
            match = re.fullmatch(r"(?:基金|查询基金)\s*([0-9]{6})", text)
            if match:
                return self._fund(match[1])
            return "暂不支持该命令。发送“帮助”查看只读查询功能。"
        except (OSError, ValueError, sqlite3.Error):
            return "所需本地数据缺失、异常或最新任务尚未成功。未使用估算数据替代，请查询系统状态。"

    def _fund(self, code: str) -> str:
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        # mode=ro 不创建库、不初始化 schema，不干扰采集任务。
        uri = self.config.database.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
            rows = connection.execute(
                """SELECT payload FROM fund_nav WHERE symbol=? AND available_at<=?
                AND day=(SELECT MAX(day) FROM fund_nav WHERE symbol=? AND available_at<=?)
                ORDER BY available_at DESC, fetched_at DESC, version DESC""",
                (code, timestamp(now), code, timestamp(now)),
            ).fetchall()
        if not rows:
            return f"基金 {code} 暂无本地已采集净值。没有自动发起外部采集。"
        records = [Observation.model_validate_json(row[0]) for row in rows]
        latest: dict[str, Observation] = {}
        for record in records:
            latest.setdefault(record.source, record)
        if len({row.values["nav"] for row in latest.values()}) != 1:
            return "最新净值存在来源冲突，暂停展示，请检查本地数据。"
        row = records[0]
        return "\n".join(
            (
                f"基金 {code}",
                f"最新已采集单位净值 {row.values['nav']}",
                f"净值业务日 {row.day}",
                f"数据来源 {row.source}",
                f"获取时间 {row.fetched_at.isoformat()}",
                f"数据类型 {'synthetic 测试样本' if row.synthetic else '实际公开数据'}",
                "这不是实时估值，请核对净值日期。未生成买卖建议。",
            )
        )
