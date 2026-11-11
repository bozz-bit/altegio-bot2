"""SQLite: одноразовые подтверждения и журнал выполнения без автоматического повтора."""
import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from rules import Plan, Step


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS plans (
                id TEXT PRIMARY KEY, owner INTEGER, chat INTEGER, digest TEXT,
                body TEXT, expires REAL, state TEXT, day TEXT
            );
            CREATE TABLE IF NOT EXISTS executions (
                location INTEGER, appointment INTEGER, state TEXT,
                PRIMARY KEY(location, appointment)
            );
            CREATE TABLE IF NOT EXISTS events (
                location INTEGER, appointment INTEGER, step INTEGER, kind TEXT, state TEXT
            );
        """)

    def invalidate(self, owner: int, chat: int):
        with self.db:
            self.db.execute("UPDATE plans SET state='superseded' WHERE owner=? AND chat=? AND state='pending'", (owner, chat))

    def put(self, owner: int, chat: int, report: str, plan: Plan, day: date, ttl: int = 1800) -> str:
        digest = hashlib.sha256(" ".join(report.split()).encode()).hexdigest()
        key = uuid.uuid4().hex
        with self.db:
            # Повтор завершённого/начатого отчёта не исполняем даже после перезапуска.
            found = self.db.execute("SELECT 1 FROM plans WHERE digest=? AND day=? AND state='claimed'", (digest, day.isoformat())).fetchone()
            if found:
                raise ValueError("Этот отчёт уже подтверждали. Проверьте результат в Altegio.")
            body = json.dumps(asdict(plan), default=lambda x: x.isoformat(), ensure_ascii=False)
            self.db.execute("INSERT INTO plans VALUES (?,?,?,?,?,?,?,?)", (key, owner, chat, digest, body, time.time() + ttl, "pending", day.isoformat()))
        return key

    def claim(self, key: str, owner: int, chat: int, action: str, day: date) -> Plan | None:
        if action not in {"ok", "no"}:
            return None
        with self.db:
            changed = self.db.execute("""UPDATE plans SET state=? WHERE id=? AND owner=? AND chat=?
                AND state='pending' AND expires>? AND day=?""", ("claimed" if action == "ok" else "cancelled", key, owner, chat, time.time(), day.isoformat())).rowcount
            if changed != 1:
                return None
            body = json.loads(self.db.execute("SELECT body FROM plans WHERE id=?", (key,)).fetchone()[0])
        body["visit_date"] = date.fromisoformat(body["visit_date"])
        for step in body["steps"]:
            if step["kind"] == "create_next":
                step["args"]["dt"] = datetime.fromisoformat(step["args"]["dt"])
        body["steps"] = [Step(**s) for s in body["steps"]]
        return Plan(**body)

    def begin_execution(self, location: int, appointment: int) -> bool:
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO executions VALUES (?,?,'started')", (location, appointment)).rowcount == 1

    def event(self, location: int, appointment: int, step: int, kind: str, state: str):
        with self.db:
            self.db.execute("INSERT INTO events VALUES (?,?,?,?,?)", (location, appointment, step, kind, state))

    def finish(self, location: int, appointment: int, state: str):
        with self.db:
            self.db.execute("UPDATE executions SET state=? WHERE location=? AND appointment=?", (state, location, appointment))

    def close(self):
        self.db.close()
