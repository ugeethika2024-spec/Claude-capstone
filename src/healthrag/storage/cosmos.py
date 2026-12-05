"""CosmosLite: SQLite-backed stand-in for Azure Cosmos DB (SQL API).
Every document carries `hospital_tenant_id` (the partition key); all reads require it.
Simulates RU charging so the SRE agent can detect throttling."""
from __future__ import annotations
import json, sqlite3, threading, time
from pathlib import Path
from typing import Any
from ..config import DATA

CONTAINERS = ("entities", "edges", "chunks", "communities", "telemetry", "incidents", "snapshots")


class Throttled(Exception):
    """Equivalent of Cosmos HTTP 429."""


class CosmosLite:
    def __init__(self, path: Path | None = None, ru_per_sec: int = 40000):
        self.path = Path(path or DATA / "db" / "cosmos.sqlite")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._lock = threading.Lock()
        self.ru_per_sec = ru_per_sec
        self._win_start = time.monotonic()
        self._win_ru = 0.0
        self.total_ru = 0.0
        self.throttle_count = 0
        self.force_throttle = False   # chaos hook
        with self._conn() as c:
            for name in CONTAINERS:
                c.execute(f"CREATE TABLE IF NOT EXISTS {name}(pk TEXT NOT NULL, id TEXT NOT NULL, doc TEXT NOT NULL, PRIMARY KEY(pk,id))")

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.c = c
        return c

    def _charge(self, ru: float):
        with self._lock:
            now = time.monotonic()
            if now - self._win_start >= 1.0:
                self._win_start, self._win_ru = now, 0.0
            self._win_ru += ru
            self.total_ru += ru
            if self.force_throttle or self._win_ru > self.ru_per_sec:
                self.throttle_count += 1
                raise Throttled("429 RequestRateTooLarge")

    @property
    def ru_utilization(self) -> float:
        with self._lock:
            if time.monotonic() - self._win_start >= 1.0:
                return 0.0
            return self._win_ru / self.ru_per_sec

    def upsert(self, container: str, tenant: str, doc: dict[str, Any]):
        assert container in CONTAINERS
        doc = {**doc, "hospital_tenant_id": tenant}
        body = json.dumps(doc)
        self._charge(5 + len(body) / 1024 * 5)
        c = self._conn()
        c.execute(f"INSERT OR REPLACE INTO {container}(pk,id,doc) VALUES(?,?,?)", (tenant, str(doc["id"]), body))
        c.commit()

    def upsert_many(self, container: str, tenant: str, docs: list[dict]):
        c = self._conn()
        rows = [(tenant, str(d["id"]), json.dumps({**d, "hospital_tenant_id": tenant})) for d in docs]
        c.executemany(f"INSERT OR REPLACE INTO {container}(pk,id,doc) VALUES(?,?,?)", rows)
        c.commit()

    def get(self, container: str, tenant: str, id_: str) -> dict | None:
        self._charge(1)
        r = self._conn().execute(f"SELECT doc FROM {container} WHERE pk=? AND id=?", (tenant, id_)).fetchone()
        return json.loads(r[0]) if r else None

    def query(self, container: str, tenant: str, limit: int | None = None, newest_first: bool = False) -> list[dict]:
        self._charge(3)
        q = f"SELECT doc FROM {container} WHERE pk=?"
        if newest_first:
            q += " ORDER BY rowid DESC"
        if limit:
            q += f" LIMIT {int(limit)}"
        return [json.loads(r[0]) for r in self._conn().execute(q, (tenant,))]

    def delete_partition(self, container: str, tenant: str):
        c = self._conn()
        c.execute(f"DELETE FROM {container} WHERE pk=?", (tenant,))
        c.commit()
