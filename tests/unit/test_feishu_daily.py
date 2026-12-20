"""主动日报离线测试，所有账户与报告均为隔离 mock 样本。"""

import json
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from fundpilot.notifications.commands import ReadOnlyCommands
from fundpilot.notifications.config import FeishuConfig
from fundpilot.notifications.daily import DailyPublisher
from fundpilot.notifications.feishu import run_worker
from fundpilot.notifications.inbox import Inbox, IncomingMessage
from fundpilot.scheduler.config import DailyConfig
from fundpilot.simulation.models import Account, Snapshot
from fundpilot.simulation.paper import PaperDayReport


@pytest.fixture
def setup_publisher(tmp_path):
    config = DailyConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        symbol="000001",
        confirmation_days=1,
        settlement_days=3,
        cutoff="15:00",
    )
    at = datetime.now(ZoneInfo("Asia/Shanghai"))
    # actual 枚举仅用于验证生产过滤条件，数据全部人工构造，不连接日常库。
    account = Account(
        account_id="paper",
        data_mode="actual",
        created_at=at,
        last_event_at=at,
        initial_cash=Decimal("1000"),
        available_cash=Decimal("1000"),
    )
    snapshot = Snapshot(
        day=at.date(),
        at=at,
        data_mode="actual",
        available_cash=Decimal("1000"),
        frozen_cash=0,
        unsettled_cash=0,
        dividend_receivable=0,
        contributed=1000,
        fees=0,
        positions=[],
        total_assets=1000,
        profit=0,
    )
    report = PaperDayReport(
        account_id="paper",
        strategy_id="mock",
        strategy_version="1",
        day=at.date(),
        at=at,
        status="completed",
        decision_count=0,
        snapshot=snapshot,
        account=account,
        data_mode="actual",
    )
    payload = dict(status="completed", day=str(at.date()), report=report.model_dump(mode="json"))
    config.report_dir.mkdir(parents=True)
    path = config.report_dir / "pipeline-latest.json"
    path.write_text(json.dumps(payload))
    inbox = Inbox(tmp_path / "mock.sqlite3", "mock-binding")
    sent = []
    publisher = DailyPublisher(inbox, config, "oc_mock", lambda *args: sent.append(args))
    return publisher, inbox, path, payload, sent


def poll(publisher):
    publisher.next_poll = 0
    publisher()


def test_send_and_reuse_across_restart(setup_publisher):
    publisher, inbox, path, payload, sent = setup_publisher
    publisher()
    assert len(sent) == 1
    assert sent[0][0] == "oc_mock"
    assert "模拟" in sent[0][1] and "1000" in sent[0][1]
    poll(publisher)
    payload["reused"] = True
    path.write_text(json.dumps(payload))
    publisher = DailyPublisher(inbox, publisher.config, "oc_mock", publisher.send)
    publisher()
    assert len(sent) == 1
    with inbox.connection() as db:
        assert db.execute("SELECT status FROM daily_outbox").fetchone()[0] == "done"


@pytest.mark.parametrize(
    "case",
    [
        "paused",
        "failed",
        "yesterday",
        "future",
        "synthetic",
        "no_snapshot",
        "other_account",
        "report_paused",
    ],
)
def test_skip_unusable_report(setup_publisher, case):
    publisher, inbox, path, payload, sent = setup_publisher
    if case in {"paused", "failed"}:
        payload["status"] = case
    elif case in {"yesterday", "future"}:
        offset = -1 if case == "yesterday" else 1
        payload["day"] = str(
            datetime.now(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=offset)
        )
    elif case == "synthetic":
        payload["report"]["data_mode"] = "synthetic"
    elif case == "no_snapshot":
        payload["report"]["snapshot"] = None
    elif case == "other_account":
        payload["report"]["account_id"] = "other"
    else:
        payload["report"]["status"] = "paused"
    path.write_text(json.dumps(payload))
    publisher()
    assert not sent


def test_missing_and_malformed(setup_publisher):
    publisher, _, path, _, sent = setup_publisher
    path.unlink()
    publisher()
    assert not sent
    path.write_text("invalid json")
    publisher.next_poll = 0
    with pytest.raises(ValueError):
        publisher()
    assert not sent


def test_failure_retry_same_content_uuid_and_limit(setup_publisher):
    publisher, inbox, path, payload, sent = setup_publisher

    def fail(*args):
        sent.append(args)
        raise RuntimeError("mock-secret-must-not-log")

    publisher.send = fail
    publisher()
    payload["report"]["snapshot"]["available_cash"] = "999"
    path.write_text(json.dumps(payload))
    for _ in range(4):
        with inbox.connection() as db:
            db.execute("UPDATE daily_outbox SET next_attempt=0")
        publisher = DailyPublisher(inbox, publisher.config, "oc_mock", fail)
        publisher()
    assert len(sent) == 3
    assert sent[0] == sent[1] == sent[2]
    with inbox.connection() as db:
        assert db.execute("SELECT status FROM daily_outbox").fetchone()[0] == "failed"


def test_expire_uncertain_send(setup_publisher):
    publisher, inbox, _, _, sent = setup_publisher

    def fail(*args):
        raise RuntimeError("mock network uncertainty")

    publisher.send = fail
    publisher()
    with inbox.connection() as db:
        db.execute("UPDATE daily_outbox SET next_attempt=0,created_at=created_at-601")
    publisher.send = lambda *args: sent.append(args)
    poll(publisher)
    assert not sent
    with inbox.connection() as db:
        assert db.execute("SELECT status FROM daily_outbox").fetchone()[0] == "failed"


def test_poll_interval(setup_publisher):
    publisher, _, path, _, sent = setup_publisher
    publisher()
    path.write_text("invalid")
    publisher()  # 30 秒内不重复读取文件。
    assert len(sent) == 1


def test_publish_failure_does_not_block_replies(setup_publisher):
    publisher, inbox, _, _, _ = setup_publisher
    inbox.enqueue(IncomingMessage("om_mock", "ou_mock", "oc_mock", "绑定 mock-binding"))
    stop = threading.Event()
    replies = []

    def publish():
        raise RuntimeError("mock private diagnostic")

    def reply(message_id, text):
        replies.append(text)
        stop.set()

    run_worker(inbox, ReadOnlyCommands(publisher.config), reply, stop, publish)
    assert len(replies) == 1
    assert "支持命令" in replies[0]


def test_publish_disabled_by_default(tmp_path):
    config = FeishuConfig(
        storage_root=tmp_path,
        data_dir=tmp_path / "data",
        daily_config=tmp_path / "daily.json",
        credentials_file=tmp_path / "credentials.env",
    )
    assert config.daily_chat_id is None
