"""飞书固定 mock 事件和隔离数据库测试，不访问网络。"""

import json
import logging
import threading
from pathlib import Path

import pytest
from pydantic import ValidationError

from fundpilot.notifications.commands import ReadOnlyCommands, clean_text
from fundpilot.notifications.config import FeishuConfig, FeishuSecrets
from fundpilot.notifications.feishu import SafeSDKLog, parse_message, run_worker
from fundpilot.notifications.inbox import Inbox, IncomingMessage
from fundpilot.notifications.systemd import render_service
from fundpilot.scheduler.config import DailyConfig


def event(chat_type="p2p", text="帮助", **changes):
    message = dict(
        message_id="om_mock",
        chat_id="oc_mock",
        chat_type=chat_type,
        message_type="text",
        content=json.dumps({"text": text}),
        mentions=[],
    )
    message.update(changes)
    return {
        "header": {"app_id": "cli_mock"},
        "event": {
            "sender": {"sender_type": "user", "sender_id": {"open_id": "ou_owner"}},
            "message": message,
        },
    }


def incoming(id="om_mock", user="ou_owner", text="帮助"):
    return IncomingMessage(id, user, "oc_mock", text)


def daily(tmp_path):
    return DailyConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        symbol="000001",
        confirmation_days=1,
        settlement_days=3,
        cutoff="15:00",
    )


def test_parse_group_and_private_same_command():
    private = parse_message(event(), "cli_mock", "ou_bot")
    assert private.text == "帮助"
    assert parse_message(event("group"), "cli_mock", "ou_bot") is None
    group = event(
        "group",
        "@_user_1 帮助",
        mentions=[{"key": "@_user_1", "id": {"open_id": "ou_bot"}}],
    )
    assert parse_message(group, "cli_mock", "ou_bot").text == private.text
    group["event"]["message"]["mentions"][0]["id"]["open_id"] = "ou_other"
    assert parse_message(group, "cli_mock", "ou_bot") is None


@pytest.mark.parametrize("payload", [{}, {"header": None}, {"header": {"app_id": "other"}}])
def test_invalid_event(payload):
    assert parse_message(payload, "cli_mock", "ou_bot") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"message_type": "image"},
        {"content": "invalid"},
        {"content": "[]"},
        {"content": '{"text": 123}'},
        {"chat_type": "unknown"},
        {"message_id": ""},
    ],
)
def test_invalid_message(changes):
    assert parse_message(event(**changes), "cli_mock", "ou_bot") is None


def test_ignore_robot():
    data = event()
    data["event"]["sender"]["sender_type"] = "app"
    assert parse_message(data, "cli_mock", "ou_bot") is None


def test_clean_text():
    assert clean_text("@_user_1 基金 000001", ("@_user_1",)) == "基金 000001"


def test_binding_persistence_and_dedup(tmp_path):
    path = tmp_path / "inbox.db"
    inbox = Inbox(path, "mock-bind-code")
    assert not inbox.enqueue(incoming())
    assert inbox.enqueue(incoming(text="绑定 mock-bind-code"))
    assert not inbox.enqueue(incoming(text="绑定 mock-bind-code"))
    assert not inbox.enqueue(incoming("second", "ou_other"))
    with inbox.connection() as db:
        assert db.execute("SELECT command FROM inbox").fetchone()[0] == "帮助"
    inbox = Inbox(path, "mock-bind-code")
    assert inbox.enqueue(incoming("second"))
    row = inbox.take()
    assert row["command"] == "帮助"
    inbox.response(row["message_id"], "mock-response")
    inbox.finish(row["message_id"], True)


def test_recovery_limit_and_retry(tmp_path):
    path = tmp_path / "inbox.db"
    inbox = Inbox(path, "mock-bind-code", limit=1)
    inbox.enqueue(incoming(text="绑定 mock-bind-code"))
    with pytest.raises(RuntimeError, match="full"):
        inbox.enqueue(incoming("second"))
    assert inbox.take()
    inbox = Inbox(path, "mock-bind-code")
    assert inbox.take()  # 中断时 sending 恢复为 pending
    inbox.finish("om_mock", False)
    assert inbox.take() is None
    with inbox.connection() as db:
        db.execute("UPDATE inbox SET next_attempt=0")
    assert inbox.take()
    inbox.finish("om_mock", False)
    with inbox.connection() as db:
        assert db.execute("SELECT status FROM inbox").fetchone()[0] == "failed"


def test_worker_reply(tmp_path):
    inbox = Inbox(tmp_path / "inbox.db", "mock-bind-code")
    inbox.enqueue(incoming(text="绑定 mock-bind-code"))
    stop = threading.Event()
    replies = []

    def reply(message_id, text):
        replies.append((message_id, text))
        stop.set()

    run_worker(inbox, ReadOnlyCommands(daily(tmp_path)), reply, stop)
    assert "支持命令" in replies[0][1]
    with inbox.connection() as db:
        assert db.execute("SELECT status FROM inbox").fetchone()[0] == "done"


def test_commands_missing_and_unknown(tmp_path):
    commands = ReadOnlyCommands(daily(tmp_path))
    assert "只读" in commands.execute("帮助")
    for command in ("日报", "模拟持仓", "系统状态", "基金 000001"):
        assert "缺失" in commands.execute(command)
    assert "暂不支持" in commands.execute("执行任意代码")


def test_status_does_not_leak_raw_error(tmp_path):
    config = daily(tmp_path)
    config.report_dir.mkdir(parents=True)
    (config.report_dir / "pipeline-latest.json").write_text(
        json.dumps({"status": "failed", "day": "2025-01-01", "reason": "mock-secret-error"})
    )
    commands = ReadOnlyCommands(config)
    assert "failed" in commands.execute("状态")
    assert "mock-secret-error" not in commands.execute("状态")
    assert "缺失" in commands.execute("日报")


def test_credentials_and_service(tmp_path):
    credentials = tmp_path / "credentials.env"
    credentials.write_text(
        "FEISHU_APP_ID=cli_mock\nFEISHU_APP_SECRET=mock-secret\n"
        "FEISHU_BOT_OPEN_ID=ou_bot\nFEISHU_BIND_CODE=mock-code\n"
    )
    config = FeishuConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        daily_config=tmp_path / "daily.json",
        credentials_file=credentials,
    )
    credentials.chmod(0o644)
    with pytest.raises(ValueError, match="permissions"):
        config.secrets()
    credentials.chmod(0o600)
    assert "mock-secret" not in repr(config.secrets())
    service = render_service(config, tmp_path / "config.json", tmp_path, "smile")
    assert "fundpilot.notifications" in service
    assert "mock-secret" not in service
    assert "Restart=on-failure" in service
    with pytest.raises(ValueError):
        render_service(config, Path("relative"), tmp_path, "smile")
    with pytest.raises(ValidationError):
        config.model_copy().model_validate({**config.model_dump(), "data_dir": "/outside"})


def test_sdk_log_does_not_leak(caplog):
    record = logging.LogRecord(
        "Lark", logging.INFO, "", 0, "connected to wss://example?token=mock-secret", (), None
    )
    with caplog.at_level(logging.INFO):
        SafeSDKLog().emit(record)
    assert "已建立" in caplog.text
    assert "mock-secret" not in caplog.text


def test_secret_repr():
    config = FeishuSecrets(
        app_id="cli_mock", app_secret="mock-secret", bot_open_id="ou_bot", bind_code="mock-code"
    )
    assert "mock-secret" not in str(config)


def test_report_reads_synthetic_positions(tmp_path):
    from datetime import date
    from decimal import Decimal

    from conftest import nav, stamp, synthetic_calendar, synthetic_rules
    from fundpilot.simulation import DailyPaperRunner, SimulationEngine, SimulationRepository
    from fundpilot.storage import SQLiteStore
    from fundpilot.strategies.baseline import BuyAndHoldStrategy

    config = daily(tmp_path)
    config.report_dir.mkdir(parents=True)
    with SQLiteStore(config.database) as store:
        repository = SimulationRepository(store)
        engine = SimulationEngine(repository, [synthetic_calendar()], [synthetic_rules()])
        engine.create_account("paper", Decimal("1000"), stamp("2025-01-02", "08:00"))
        runner = DailyPaperRunner(engine, repository, tmp_path / "reports")
        runner.run(
            "paper",
            BuyAndHoldStrategy("000001"),
            stamp("2025-01-02", "21:00"),
            [nav("2025-01-02")],
            {"000001": date(2025, 1, 2)},
        )
        report = runner.run(
            "paper",
            BuyAndHoldStrategy("000001"),
            stamp("2025-01-06", "21:00"),
            [nav("2025-01-03"), nav("2025-01-06")],
            {"000001": date(2025, 1, 6)},
        )
    (config.report_dir / "pipeline-latest.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "report": report.model_dump(mode="json"),
            }
        )
    )
    response = ReadOnlyCommands(config).execute("模拟持仓")
    assert "基金 000001" in response
    assert "synthetic" in response
    assert "净值日 2025-01-06" in response


def test_fund_revisions_conflict_and_availability(tmp_path):
    from conftest import stamp
    from fundpilot.ingestion.models import Observation
    from fundpilot.storage import SQLiteStore
    from fundpilot.storage.market import MarketRepository, timestamp

    config = daily(tmp_path)
    with SQLiteStore(config.database) as store:
        MarketRepository(store, allow_synthetic=True)
        store.execute("PRAGMA foreign_keys=OFF")

        def insert(source, value, version, at):
            record = Observation(
                dataset="fund_nav",
                symbol="000001",
                day=stamp("2025-01-02").date(),
                values={"nav": value},
                source=source,
                fetched_at=at,
                available_at=at,
                synthetic=True,
            )
            store.execute(
                "INSERT INTO fund_nav VALUES (?,?,?,?,?,?,?,?)",
                (
                    "000001",
                    "2025-01-02",
                    source,
                    version,
                    timestamp(at),
                    timestamp(at),
                    record.model_dump_json(),
                    "mock-job",
                ),
            )
            store.connection.commit()

        insert("mock-source", "1", 1, stamp("2025-01-03"))
        insert("mock-source", "1.1", 2, stamp("2025-01-04"))
        insert("mock-future", "9", 1, stamp("2099-01-01"))
        commands = ReadOnlyCommands(config)
        response = commands.execute("基金 000001")
        assert "单位净值 1.1" in response
        assert "synthetic" in response
        assert "暂无" in commands.execute("基金 999999")
        insert("mock-conflict", "2", 1, stamp("2025-01-05"))
        assert "冲突" in commands.execute("基金 000001")


def test_worker_retry_reuses_saved_response(tmp_path):
    inbox = Inbox(tmp_path / "inbox.db", "mock-bind-code")
    inbox.enqueue(incoming(text="绑定 mock-bind-code"))
    stop = threading.Event()

    def fail(message_id, text):
        stop.set()
        raise RuntimeError("mock network failure")

    commands = ReadOnlyCommands(daily(tmp_path))
    run_worker(inbox, commands, fail, stop)
    with inbox.connection() as db:
        row = db.execute("SELECT * FROM inbox").fetchone()
        assert row["status"] == "pending"
        assert "支持命令" in row["response"]
        db.execute("UPDATE inbox SET next_attempt=0")
    stop.clear()
    responses = []

    def reply(message_id, text):
        responses.append(text)
        stop.set()

    run_worker(inbox, commands, reply, stop)
    assert responses == [row["response"]]
