"""固定 mock 报告和 HTTP 响应，禁止实时 API 及日常账户写入。"""

import json
import logging
from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock
from urllib.error import URLError
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from fundpilot.ai.config import AISecrets, DailyAIConfig
from fundpilot.ai.daily import (
    DailyInsight,
    DailyInsightInput,
    DailyInsightService,
    OpenAICompatibleProvider,
    ProviderResult,
)
from fundpilot.notifications.config import FeishuConfig
from fundpilot.notifications.daily import DailyPublisher
from fundpilot.notifications.inbox import Inbox
from fundpilot.scheduler.config import DailyConfig
from fundpilot.simulation.models import Account, Snapshot
from fundpilot.simulation.paper import PaperDayReport
from fundpilot.strategies.models import Signal


@pytest.fixture
def report():
    at = datetime.now(ZoneInfo("Asia/Shanghai"))
    return PaperDayReport(
        account_id="paper",
        strategy_id="mock",
        strategy_version="1",
        day=at.date(),
        at=at,
        status="completed",
        decision_count=1,
        data_mode="actual",
        account=Account(
            account_id="paper",
            data_mode="actual",
            created_at=at,
            last_event_at=at,
            initial_cash=Decimal("1000"),
            available_cash=Decimal("1000"),
        ),
        snapshot=Snapshot(
            day=at.date(),
            at=at,
            data_mode="actual",
            available_cash=1000,
            frozen_cash=0,
            unsettled_cash=0,
            dividend_receivable=0,
            contributed=1000,
            fees=0,
            positions=[],
            total_assets=1000,
            profit=0,
        ),
        signals=(
            Signal(
                strategy_id="mock",
                strategy_version="1",
                action="BUY",
                symbol="000001",
                amount=Decimal("100"),
                reason="mock private reason must not leave host",
            ),
        ),
        assumptions=("mock-private-assumption",),
    )


def result():
    return ProviderResult(
        insight=DailyInsight(
            interpretation="当前是模拟账户汇总。",
            observations=["观察以已保存数据为准。"],
            limitations=["没有行情序列，无法判断市场走势。"],
        ),
        input_tokens=200,
        output_tokens=100,
    )


def mock_provider():
    provider = Mock()
    provider.model = "mock-model"
    provider.analyze.return_value = result()
    return provider


def test_input_allowlist(report):
    value = DailyInsightInput.from_report(report).model_dump(mode="json")
    assert set(value) == {
        "day",
        "data_mode",
        "total_assets_cny",
        "contributed_cny",
        "simulated_profit_cny",
        "buy_signal_count",
        "sell_signal_count",
        "hold_signal_count",
    }
    serialized = json.dumps(value)
    assert "000001" not in serialized and "private" not in serialized
    assert value["total_assets_cny"] == "1000"
    assert value["buy_signal_count"] == 1
    assert value["sell_signal_count"] == value["hold_signal_count"] == 0


def test_missing_snapshot(report):
    with pytest.raises(ValueError):
        DailyInsightInput.from_report(report.model_copy(update={"snapshot": None}))


def test_persistent_cache_and_usage(tmp_path, report):
    provider = mock_provider()
    path = tmp_path / "mock.sqlite3"
    service = DailyInsightService(path, provider)
    text = service.analyze(report)
    assert "AI 辅助解读" in text
    assert DailyInsightService(path, provider).analyze(report) == text
    assert provider.analyze.call_count == 1
    with service.connection() as db:
        row = db.execute("SELECT * FROM daily_ai_analysis").fetchone()
        assert row["status"] == "completed"
        assert row["input_tokens"] == 200 and row["output_tokens"] == 100
        assert "private" not in str(dict(row))


def test_changed_input_no_second_charge(tmp_path, report):
    provider = mock_provider()
    service = DailyInsightService(tmp_path / "mock.sqlite3", provider)
    service.analyze(report)
    other = report.model_copy(
        update={"snapshot": report.snapshot.model_copy(update={"profit": Decimal("10")})}
    )
    assert service.analyze(other) is None
    assert provider.analyze.call_count == 1


def test_provider_failure_cached_and_redacted(tmp_path, report, caplog):
    provider = mock_provider()
    provider.analyze.side_effect = RuntimeError("mock-secret-content")
    service = DailyInsightService(tmp_path / "mock.sqlite3", provider)
    with caplog.at_level(logging.WARNING):
        assert service.analyze(report) is None
        assert service.analyze(report) is None
    assert provider.analyze.call_count == 1
    assert "mock-secret-content" not in caplog.text
    with service.connection() as db:
        assert db.execute("SELECT status FROM daily_ai_analysis").fetchone()[0] == "failed"


def test_interrupted_request_no_second_charge(tmp_path, report):
    provider = mock_provider()
    provider.analyze.side_effect = KeyboardInterrupt
    path = tmp_path / "mock.sqlite3"
    service = DailyInsightService(path, provider)
    with pytest.raises(KeyboardInterrupt):
        service.analyze(report)
    assert DailyInsightService(path, provider).analyze(report) is None
    assert provider.analyze.call_count == 1


def response_payload():
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning"},
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": result().insight.model_dump_json()},
                ],
            },
        ],
        "usage": {"input_tokens": 200, "output_tokens": 100},
    }


def http_mock(monkeypatch, payload):
    response = Mock()
    response.read.return_value = json.dumps(payload).encode()
    context = Mock()
    context.__enter__ = Mock(return_value=response)
    context.__exit__ = Mock(return_value=False)
    http = Mock(return_value=context)
    monkeypatch.setattr("fundpilot.ai.daily.urlopen", http)
    return http


def test_openai_request_and_parse(monkeypatch, report):
    http = http_mock(monkeypatch, response_payload())
    provider = OpenAICompatibleProvider(
        "mock-key", "https://mock.example/v1/responses", "mock-model", "responses"
    )
    parsed = provider.analyze(DailyInsightInput.from_report(report))
    assert parsed == result()
    args, kwargs = http.call_args
    request = args[0]
    payload = json.loads(request.data)
    assert request.full_url == "https://mock.example/v1/responses"
    assert request.headers["Authorization"] == "Bearer mock-key"
    assert payload["store"] is False
    assert payload["max_output_tokens"] == 700
    assert "tools" not in payload and "previous_response_id" not in payload
    assert payload["text"]["format"]["strict"] is True
    assert "000001" not in payload["input"] and "private" not in payload["input"]
    assert kwargs["timeout"] == 30
    assert "mock-key" not in repr(provider)


@pytest.mark.parametrize(
    "case", ["incomplete", "refusal", "invalid_json", "missing_text", "wrong_schema", "no_usage"]
)
def test_openai_response_edge_cases(monkeypatch, report, case):
    payload = response_payload()
    if case == "incomplete":
        payload["status"] = "incomplete"
    elif case == "refusal":
        payload["output"] = [
            {"type": "message", "content": [{"type": "refusal", "refusal": "mock refusal"}]}
        ]
    elif case == "invalid_json":
        payload["output_text"] = "not json"
    elif case == "missing_text":
        payload["output"] = []
    elif case == "wrong_schema":
        payload["output_text"] = '{"unknown":"mock"}'
    else:
        payload.pop("usage")
    http_mock(monkeypatch, payload)
    provider = OpenAICompatibleProvider(
        "mock-key", "https://mock.example/v1/responses", "mock-model", "responses"
    )
    if case == "no_usage":
        parsed = provider.analyze(DailyInsightInput.from_report(report))
        assert parsed.input_tokens is None and parsed.output_tokens is None
    else:
        with pytest.raises((RuntimeError, ValueError)):
            provider.analyze(DailyInsightInput.from_report(report))


def test_openai_http_error(monkeypatch, report):
    monkeypatch.setattr("fundpilot.ai.daily.urlopen", Mock(side_effect=URLError("mock secret")))
    with pytest.raises(RuntimeError, match="compatible model request failed"):
        OpenAICompatibleProvider(
            "mock-key", "https://mock.example/v1/responses", "mock-model", "responses"
        ).analyze(DailyInsightInput.from_report(report))


@pytest.mark.parametrize("case", ["oversized", "invalid"])
def test_bounded_response(monkeypatch, report, case):
    http = http_mock(monkeypatch, {})
    http.return_value.__enter__.return_value.read.return_value = (
        b"a" * 65537 if case == "oversized" else b"invalid"
    )
    with pytest.raises(RuntimeError):
        OpenAICompatibleProvider(
            "mock-key", "https://mock.example/v1/responses", "mock-model", "responses"
        ).analyze(DailyInsightInput.from_report(report))


def test_config_permissions_disabled_and_fallback(tmp_path, caplog):
    path = tmp_path / "credentials.env"
    path.write_text("AI_API_KEY=mock-key\n")
    path.chmod(0o644)
    config = DailyAIConfig(
        api_url="https://mock.example/v1/chat/completions",
        model="mock-model",
        credentials_file=path,
    )
    assert config.build_service(tmp_path) is None
    with pytest.raises(ValueError, match="permissions"):
        config.load_key()
    with caplog.at_level(logging.WARNING):
        assert config.model_copy(update={"enabled": True}).build_service(tmp_path) is None
    assert "mock-key" not in caplog.text
    path.chmod(0o600)
    assert config.load_key() == "mock-key"
    assert config.model_copy(update={"enabled": True}).build_service(tmp_path) is not None
    assert "mock-key" not in repr(AISecrets(api_key="mock-key"))
    with pytest.raises(ValidationError):
        FeishuConfig(
            storage_root=tmp_path,
            data_dir=tmp_path / "data",
            daily_config=tmp_path / "daily.json",
            credentials_file=path,
            daily_ai={"model": "mock-model", "credentials_file": "/outside/mock.env"},
        )


def chat_payload():
    return {
        "choices": [
            {"message": {"role": "assistant", "content": result().insight.model_dump_json()}}
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 34},
    }


def test_chat_completions_compatible_request(monkeypatch, report):
    http = http_mock(monkeypatch, chat_payload())
    provider = OpenAICompatibleProvider(
        "mock-key",
        "https://third-party.example/api/v1/chat/completions",
        "vendor-model",
        "chat_completions",
        supports_json_schema=False,
    )
    parsed = provider.analyze(DailyInsightInput.from_report(report))
    assert parsed.input_tokens == 12 and parsed.output_tokens == 34
    payload = json.loads(http.call_args.args[0].data)
    assert payload["model"] == "vendor-model"
    assert payload["store"] is False
    assert payload["response_format"] == {"type": "json_object"}
    assert "tools" not in payload


def test_chat_completions_schema_and_rejection(monkeypatch, report):
    payload = chat_payload()
    payload["choices"][0]["message"]["refusal"] = "mock refusal"
    http_mock(monkeypatch, payload)
    provider = OpenAICompatibleProvider(
        "mock-key",
        "https://third-party.example/v1/chat/completions",
        "model",
        "chat_completions",
    )
    with pytest.raises(RuntimeError, match="refused"):
        provider.analyze(DailyInsightInput.from_report(report))
    http = http_mock(monkeypatch, chat_payload())
    provider.analyze(DailyInsightInput.from_report(report))
    schema = json.loads(http.call_args.args[0].data)["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["additionalProperties"] is False


def test_blank_provider_config_and_url_validation(tmp_path):
    config = DailyAIConfig(credentials_file=tmp_path / "missing.env")
    assert config.api_url is None and config.model is None
    assert config.build_service(tmp_path) is None
    with pytest.raises(ValidationError):
        DailyAIConfig(api_url="http://unsafe.example/v1", credentials_file=tmp_path / "x")
    with pytest.raises(ValidationError):
        DailyAIConfig(api_url="https://user:pass@example/v1", credentials_file=tmp_path / "x")


@pytest.mark.parametrize("failure", [False, True])
def test_publisher_ai_success_and_fallback(tmp_path, report, failure):
    config = DailyConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        symbol="000001",
        confirmation_days=1,
        settlement_days=3,
        cutoff="15:00",
    )
    config.report_dir.mkdir(parents=True)
    (config.report_dir / "pipeline-latest.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "day": str(report.day),
                "report": report.model_dump(mode="json"),
            }
        )
    )
    provider = mock_provider()
    if failure:
        provider.analyze.side_effect = RuntimeError("mock-error")
    ai = DailyInsightService(tmp_path / "mock-ai.sqlite3", provider)
    inbox = Inbox(tmp_path / "mock-feishu.sqlite3", "mock-binding")
    sent = []
    publisher = DailyPublisher(inbox, config, "oc_mock", lambda *args: sent.append(args), ai)
    publisher()
    assert len(sent) == 1 and "模拟账户日报" in sent[0][1]
    assert ("AI 解读本次不可用" if failure else "AI 辅助解读") in sent[0][1]
    publisher.next_poll = 0
    publisher()
    assert provider.analyze.call_count == 1
    assert len(sent) == 1
