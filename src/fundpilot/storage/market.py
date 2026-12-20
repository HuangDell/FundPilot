"""金融日频数据、来源版本及采集审计，使用独立业务迁移。"""

import json
from datetime import UTC, date, datetime
from uuid import uuid4

from fundpilot.core.time import require_aware
from fundpilot.ingestion.models import DATASETS, Dataset, Observation, Request
from fundpilot.storage.sqlite import SQLiteStore


def timestamp(value: datetime) -> str:
    """统一 UTC 字符串，保证 SQL 时间比较正确。"""
    return require_aware(value).astimezone(UTC).isoformat()


class MarketRepository:
    """按来源保留修订历史，写入与任务完成状态处于同一事务。"""

    def __init__(self, store: SQLiteStore, *, allow_synthetic: bool = False):
        self.store = store
        self.allow_synthetic = allow_synthetic
        # executescript 只在初始化时调用，不能嵌入业务事务。
        store.connection.executescript("""
            CREATE TABLE IF NOT EXISTS ingestion_jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, started_at TEXT NOT NULL,
                finished_at TEXT, status TEXT NOT NULL, error TEXT, inserted INTEGER
            );
            CREATE TABLE IF NOT EXISTS provider_health (
                id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES ingestion_jobs(id),
                provider TEXT NOT NULL, success INTEGER NOT NULL,
                seconds REAL NOT NULL, error TEXT
            );
            CREATE TABLE IF NOT EXISTS data_quality_events (
                id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES ingestion_jobs(id),
                kind TEXT NOT NULL, detail TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS data_versions (
                job_id TEXT PRIMARY KEY REFERENCES ingestion_jobs(id),
                payload TEXT NOT NULL
            );
        """)
        for table in DATASETS:
            store.connection.execute(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    symbol TEXT NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL,
                    version INTEGER NOT NULL, available_at TEXT NOT NULL,
                    fetched_at TEXT NOT NULL, payload TEXT NOT NULL,
                    job_id TEXT NOT NULL REFERENCES ingestion_jobs(id),
                    PRIMARY KEY(symbol, day, source, version)
                )
            """)
            store.connection.execute(f"""
                CREATE INDEX IF NOT EXISTS {table}_asof
                ON {table}(symbol, available_at, day)
            """)
        store.connection.commit()

    def begin(self, request: Request, at: datetime) -> str:
        """持久化任务开始，进程退出后 running 状态可供审计及重新执行。"""
        job = uuid4().hex
        with self.store.transaction() as connection:
            connection.execute(
                "INSERT INTO ingestion_jobs(id, request, started_at, status) VALUES (?, ?, ?, ?)",
                (job, request.model_dump_json(), timestamp(at), "running"),
            )
        return job

    def latest_day(self, dataset: Dataset, symbol: str) -> date | None:
        """返回最后保存的业务日期，增量任务使用重叠窗口重新检查修订。"""
        if dataset not in DATASETS:
            raise ValueError("unknown dataset")
        row = self.store.execute(
            f"SELECT MAX(day) FROM {dataset} WHERE symbol = ?", (symbol,)
        ).fetchone()
        return date.fromisoformat(row[0]) if row[0] else None

    def query(
        self, dataset: Dataset, symbol: str, as_of: datetime, *, source: str | None = None
    ) -> list[Observation]:
        """每个日期取当时可见的最新版本，可按来源分别查询。"""
        if dataset not in DATASETS:
            raise ValueError("unknown dataset")
        rows = self.store.execute(
            f"""SELECT payload FROM (
                SELECT payload, day, ROW_NUMBER() OVER (
                    PARTITION BY day, source ORDER BY available_at DESC, fetched_at DESC,
                    version DESC
                ) AS rank FROM {dataset}
                WHERE symbol = ? AND available_at <= ? AND (? IS NULL OR source = ?)
            ) WHERE rank = 1 ORDER BY day""",
            (symbol, timestamp(as_of), source, source),
        ).fetchall()
        selected: dict[date, Observation] = {}
        for record in rows:
            observation = Observation.model_validate_json(record[0])
            previous = selected.get(observation.day)
            if previous and previous.values != observation.values:
                raise ValueError("conflicting sources require explicit source selection")
            if previous is None or observation.available_at > previous.available_at:
                selected[observation.day] = observation
        return [selected[day] for day in sorted(selected)]

    def history(
        self,
        dataset: Dataset,
        symbol: str,
        start: date,
        end: date,
        *,
        as_of: datetime,
        source: str | None = None,
    ) -> list[Observation]:
        """读取范围内全部已保存版本，供回放按各自可用时间选择。"""
        if dataset not in DATASETS:
            raise ValueError("unknown dataset")
        if start > end:
            raise ValueError("start must not exceed end")
        rows = self.store.execute(
            f"""SELECT payload FROM {dataset}
            WHERE symbol = ? AND day >= ? AND day <= ? AND available_at <= ?
            AND (? IS NULL OR source = ?)
            ORDER BY available_at, day, source, version""",
            (symbol, str(start), str(end), timestamp(as_of), source, source),
        ).fetchall()
        return [Observation.model_validate_json(row[0]) for row in rows]

    def finish(
        self,
        job: str,
        rows: list[Observation],
        events: list[tuple[str, str]],
        health: list[tuple[str, bool, float, str | None]],
        *,
        at: datetime,
        error: str | None = None,
        quarantine: bool = False,
    ) -> int:
        """原子保存原始标准化响应、审计、修订及任务结果。"""
        if not self.allow_synthetic and any(row.synthetic for row in rows):
            raise ValueError("synthetic data requires an isolated repository")
        inserted = 0
        with self.store.transaction() as connection:
            state = connection.execute(
                "SELECT status FROM ingestion_jobs WHERE id = ?", (job,)
            ).fetchone()
            if state is None or state[0] != "running":
                raise ValueError("job is missing or already finished")
            connection.execute(
                "INSERT INTO data_versions VALUES (?, ?)",
                (job, json.dumps([r.model_dump(mode="json") for r in rows], ensure_ascii=False)),
            )
            connection.executemany(
                """INSERT INTO provider_health(job_id, provider, success, seconds, error)
                VALUES (?, ?, ?, ?, ?)""",
                [(job, *h) for h in health],
            )
            for row in [] if error or quarantine else rows:
                table = row.dataset
                prior = connection.execute(
                    f"""SELECT payload, version, available_at FROM {table}
                    WHERE symbol = ? AND day = ? AND source = ?
                    ORDER BY version DESC LIMIT 1""",
                    (row.symbol, str(row.day), row.source),
                ).fetchone()
                if prior:
                    old = Observation.model_validate_json(prior[0])
                    if old.values == row.values:
                        continue
                    if timestamp(row.available_at) <= prior[2]:
                        raise ValueError("revision must have a later availability time")
                    events.append(("revision", f"{row.symbol} {row.day} {row.source}"))
                others = connection.execute(
                    f"""SELECT payload FROM {table} WHERE symbol = ? AND day = ?
                    AND source != ?""",
                    (row.symbol, str(row.day), row.source),
                ).fetchall()
                if any(Observation.model_validate_json(r[0]).values != row.values for r in others):
                    events.append(("source_conflict", f"{row.symbol} {row.day}"))
                version = prior[1] + 1 if prior else 1
                connection.execute(
                    f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        row.symbol,
                        str(row.day),
                        row.source,
                        version,
                        timestamp(row.available_at),
                        timestamp(row.fetched_at),
                        row.model_dump_json(),
                        job,
                    ),
                )
                inserted += 1
            connection.executemany(
                "INSERT INTO data_quality_events(job_id, kind, detail) VALUES (?, ?, ?)",
                [(job, *event) for event in events],
            )
            connection.execute(
                """UPDATE ingestion_jobs SET status = ?, error = ?, finished_at = ?, inserted = ?
                WHERE id = ?""",
                (
                    "failed"
                    if error
                    else "quarantined"
                    if quarantine
                    else "completed_with_issues"
                    if events
                    else "completed",
                    error,
                    timestamp(at),
                    inserted,
                    job,
                ),
            )
        return inserted
