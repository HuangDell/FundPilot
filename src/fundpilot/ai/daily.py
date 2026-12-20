"""每日模拟日报的最小汇总输入、结构化模型输出和持久化调用记录。"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field

from fundpilot.simulation.paper import PaperDayReport

LOGGER = logging.getLogger(__name__)


class DailyInsightInput(BaseModel):
    """允许发送到模型的日报汇总，不包括账户 ID 和单只基金持仓字段。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    day: date
    data_mode: str = Field(pattern="^(actual|synthetic)$")
    total_assets_cny: str
    contributed_cny: str
    simulated_profit_cny: str
    buy_signal_count: int = Field(ge=0)
    sell_signal_count: int = Field(ge=0)
    hold_signal_count: int = Field(ge=0)

    @classmethod
    def from_report(cls, report: PaperDayReport) -> DailyInsightInput:
        """白名单构造外发字段，不能传递模型未授权的报告内容。"""
        if report.snapshot is None:
            raise ValueError("daily report snapshot is missing")
        counts = {"BUY": 0, "SELL": 0, "HOLD": 0}
        for signal in report.signals:
            counts[signal.action] += 1
        return cls(
            day=report.day,
            data_mode=report.data_mode,
            total_assets_cny=str(report.snapshot.total_assets),
            contributed_cny=str(report.snapshot.contributed),
            simulated_profit_cny=str(report.snapshot.profit),
            buy_signal_count=counts["BUY"],
            sell_signal_count=counts["SELL"],
            hold_signal_count=counts["HOLD"],
        )


class DailyInsight(BaseModel):
    """面向日报的结构化解释，限制长度并列出数据边界。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    interpretation: str = Field(min_length=1, max_length=600)
    observations: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=3)
    limitations: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=3)

    def render(self) -> str:
        """生成适合飞书纯文本消息的简体中文片段。"""
        lines = ["AI 辅助解读（非投资建议）", self.interpretation]
        if self.observations:
            lines.append("观察")
            lines.extend(f"• {item}" for item in self.observations)
        if self.limitations:
            lines.append("数据限制")
            lines.extend(f"• {item}" for item in self.limitations)
        return "\n".join(lines)


class ProviderResult(BaseModel):
    """模型结果与供应商返回的 token 用量，不持久化外发提示词。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    insight: DailyInsight
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class InsightProvider(Protocol):
    """模型服务适配器契约。"""

    model: str

    def analyze(self, value: DailyInsightInput) -> ProviderResult:
        """解读一份汇总日报。"""
        ...


class OpenAICompatibleProvider:
    """调用用户配置的 OpenAI 兼容接口，不暴露工具或会话状态。"""

    model: str

    def __init__(
        self,
        api_key: str,
        api_url: str,
        model: str,
        api_mode: Literal["responses", "chat_completions"],
        timeout: float = 30,
        reasoning_effort: Literal["none", "low", "medium", "high"] = "none",
        supports_json_schema: bool = True,
    ) -> None:
        if not api_key or not model or not api_url.startswith("https://") or timeout <= 0:
            raise ValueError("invalid compatible model configuration")
        self._api_key = api_key
        self.api_url = api_url
        self.model = model
        self.api_mode = api_mode
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        self.supports_json_schema = supports_json_schema

    def analyze(self, value: DailyInsightInput) -> ProviderResult:
        """单次前台 HTTP 调用，关闭应用状态并限制输出长度。"""
        schema = _insight_schema()
        input_text = json.dumps(value.model_dump(mode="json"), ensure_ascii=False)
        instructions = (
            "你是 FundPilot 模拟投资研究助手。仅分析输入中实际存在的汇总字段。"
            "金额、资产、投入和盈亏都由确定性程序计算，你不得重算或修改。"
            "不得推断具体基金、持仓、市场价格或缺失数据，不得给出买卖、申购、赎回建议。"
            "只说明本日报能支持的有限观察，并把无法判断的事项列入 limitations。"
            "模拟盈亏不代表真实投资收益。用简体中文简短作答。"
        )
        format_config: dict[str, object]
        if self.supports_json_schema:
            format_config = {
                "type": "json_schema",
                "json_schema": {
                    "name": "fundpilot_daily_insight",
                    "strict": True,
                    "schema": schema,
                },
            }
        else:
            format_config = {"type": "json_object"}
        if self.api_mode == "responses":
            payload: dict[str, object] = {
                "model": self.model,
                "store": False,
                "max_output_tokens": 700,
                "reasoning": {"effort": self.reasoning_effort},
                "instructions": instructions,
                "input": input_text,
                "text": {"format": _responses_format(format_config)},
            }
        else:
            payload = {
                "model": self.model,
                "store": False,
                "max_tokens": 700,
                "messages": [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": input_text},
                ],
                "response_format": format_config,
            }
        request = Request(
            self.api_url,
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(65537)
                if len(raw) > 65536:
                    raise ValueError("model response exceeds size limit")
                response_data = json.loads(raw)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as error:
            raise RuntimeError("compatible model request failed") from error
        if not isinstance(response_data, dict):
            raise RuntimeError("compatible model response is invalid")
        text, usage = self._read_response(response_data)
        insight = DailyInsight.model_validate_json(text)
        return ProviderResult(
            insight=insight,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
        )

    def _read_response(self, data: dict[str, object]) -> tuple[str, dict[str, object]]:
        """兼容 Responses 与 Chat Completions 的常见成功响应格式。"""
        usage_value = data.get("usage")
        usage = usage_value if isinstance(usage_value, dict) else {}
        if self.api_mode == "responses":
            if data.get("status") != "completed":
                raise RuntimeError("model response did not complete")
            text = data.get("output_text")
            if not isinstance(text, str):
                text = _extract_output_text(data.get("output"))
            return text, usage
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise RuntimeError("chat completion output is missing")
        message = choices[0].get("message")
        if not isinstance(message, dict) or message.get("refusal"):
            raise RuntimeError("chat completion was refused or malformed")
        text = message.get("content")
        if not isinstance(text, str):
            raise RuntimeError("chat completion text is missing")
        normalized_usage = dict(usage)
        normalized_usage["input_tokens"] = usage.get("prompt_tokens")
        normalized_usage["output_tokens"] = usage.get("completion_tokens")
        return text, normalized_usage


def _insight_schema() -> dict[str, object]:
    """为 Responses 与 Chat Completions 共用无引用 JSON Schema。"""
    return {
        "type": "object",
        "properties": {
            "interpretation": {"type": "string", "minLength": 1, "maxLength": 600},
            "observations": {
                "type": "array",
                "items": {"type": "string", "minLength": 1, "maxLength": 200},
                "maxItems": 3,
            },
            "limitations": {
                "type": "array",
                "items": {"type": "string", "minLength": 1, "maxLength": 200},
                "maxItems": 3,
            },
        },
        "required": ["interpretation", "observations", "limitations"],
        "additionalProperties": False,
    }


def _responses_format(format_config: dict[str, object]) -> dict[str, object]:
    """将 Chat Completions JSON Schema 结构映射为 Responses text.format。"""
    if format_config["type"] == "json_object":
        return {"type": "json_object"}
    json_schema = format_config["json_schema"]
    if not isinstance(json_schema, dict):
        raise ValueError("invalid JSON schema config")
    return {
        "type": "json_schema",
        "name": json_schema["name"],
        "strict": json_schema["strict"],
        "schema": json_schema["schema"],
    }


def _extract_output_text(output: object) -> str:
    """只拼接正式 output_text 项，不把拒绝或工具数据当成分析。"""
    parts: list[str] = []
    if not isinstance(output, list):
        raise RuntimeError("OpenAI response text is missing")
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for chunk in content:
            if (
                isinstance(chunk, dict)
                and chunk.get("type") == "output_text"
                and isinstance(chunk.get("text"), str)
            ):
                parts.append(chunk["text"])
    if not parts:
        raise RuntimeError("OpenAI response text is missing")
    return "".join(parts)


class DailyInsightService:
    """每份业务日日报只调用一次，重启复用结果或明确降级到基础日报。"""

    def __init__(
        self,
        path: Path,
        provider: InsightProvider,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path, self.provider, self.clock = path, provider, clock
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS daily_ai_analysis (
                    day TEXT PRIMARY KEY, input_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('processing','completed','failed')),
                    model TEXT NOT NULL, content TEXT, input_tokens INTEGER,
                    output_tokens INTEGER, created_at REAL NOT NULL,
                    finished_at REAL
                )"""
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=0.25)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def analyze(self, report: PaperDayReport) -> str | None:
        """成功时返回复用内容，失败或处理中时返回 None，不影响日报发送。"""
        value = DailyInsightInput.from_report(report)
        serialized = value.model_dump_json()
        fingerprint = hashlib.sha256(serialized.encode()).hexdigest()
        day = str(value.day)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM daily_ai_analysis WHERE day=?", (day,)).fetchone()
            if row is not None:
                if row["input_hash"] != fingerprint:
                    LOGGER.warning("当日日报输入已变化，跳过重复 AI 请求")
                    return None
                return row["content"] if row["status"] == "completed" else None
            db.execute(
                """INSERT INTO daily_ai_analysis
                (day,input_hash,status,model,created_at) VALUES(?,?,'processing',?,?)""",
                (day, fingerprint, self.provider.model, self.clock()),
            )
        try:
            result = self.provider.analyze(value)
        except Exception:
            self._finish(day, None, None, None, False)
            LOGGER.warning("AI 日报解读失败，继续发送原始模拟日报")
            return None
        rendered = result.insight.render()
        self._finish(day, rendered, result.input_tokens, result.output_tokens, True)
        return rendered

    def _finish(
        self,
        day: str,
        content: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
        success: bool,
    ) -> None:
        with self.connection() as db:
            db.execute(
                """UPDATE daily_ai_analysis SET status=?,content=?,input_tokens=?,
                output_tokens=?,finished_at=? WHERE day=?""",
                (
                    "completed" if success else "failed",
                    content,
                    input_tokens,
                    output_tokens,
                    self.clock(),
                    day,
                ),
            )
