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
            CREATE INDEX IF NOT EXISTS idx_events_visit ON events(location,appointment);
            CREATE TABLE IF NOT EXISTS execution_results (
                location INTEGER, appointment INTEGER, step INTEGER, body TEXT,
                PRIMARY KEY(location, appointment, step)
            );
            CREATE TABLE IF NOT EXISTS user_locations (
                owner INTEGER, chat INTEGER, location INTEGER,
                PRIMARY KEY(owner, chat)
            );
            CREATE TABLE IF NOT EXISTS drafts (
                owner INTEGER, chat INTEGER, location INTEGER, history TEXT,
                expires REAL, day TEXT, PRIMARY KEY(owner,chat)
            );
            CREATE TABLE IF NOT EXISTS contexts (
                id TEXT PRIMARY KEY, owner INTEGER, chat INTEGER, location INTEGER,
                kind TEXT, body TEXT, expires REAL, state TEXT
            );
            CREATE TABLE IF NOT EXISTS selected_appointments (
                owner INTEGER, chat INTEGER, location INTEGER, body TEXT, expires REAL,
                PRIMARY KEY(owner,chat)
            );
            CREATE TABLE IF NOT EXISTS learned_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, location INTEGER,
                trigger TEXT, rule TEXT, kind TEXT, evidence_hash TEXT, updated REAL,
                UNIQUE(owner, location, trigger)
            );
        """)
        # Общая память всех филиалов. При совпадении трактовок оставляем
        # последнее пояснение пользователя; сохраняем его ID для кнопок удаления.
        with self.db:
            self.db.execute("""DELETE FROM learned_rules AS old WHERE EXISTS (
                SELECT 1 FROM learned_rules AS newer
                WHERE newer.owner=old.owner AND newer.trigger=old.trigger
                AND (newer.updated>old.updated OR (newer.updated=old.updated AND newer.id>old.id)))""")
            self.db.execute("UPDATE learned_rules SET location=0 WHERE location<>0")

    def invalidate(self, owner: int, chat: int):
        with self.db:
            self.db.execute("UPDATE plans SET state='superseded' WHERE owner=? AND chat=? AND state='pending'", (owner, chat))

    def get_location(self, owner: int, chat: int) -> int | None:
        row = self.db.execute("SELECT location FROM user_locations WHERE owner=? AND chat=?", (owner, chat)).fetchone()
        return row[0] if row else None

    def set_location(self, owner: int, chat: int, location: int):
        if type(location) is not int or location <= 0:
            raise ValueError("Некорректный филиал.")
        with self.db:
            previous = self.get_location(owner, chat)
            if previous != location:
                self.db.execute("UPDATE plans SET state='superseded' WHERE owner=? AND chat=? AND state='pending'", (owner, chat))
                self.db.execute("DELETE FROM drafts WHERE owner=? AND chat=?", (owner, chat))
                self.db.execute("DELETE FROM selected_appointments WHERE owner=? AND chat=?", (owner, chat))
                self.db.execute("UPDATE contexts SET state='expired' WHERE owner=? AND chat=?", (owner, chat))
            self.db.execute("INSERT INTO user_locations VALUES (?,?,?) ON CONFLICT(owner,chat) DO UPDATE SET location=excluded.location", (owner, chat, location))

    def get_draft(self, owner: int, chat: int, location: int, day: date) -> list[dict] | None:
        with self.db:
            self.db.execute("DELETE FROM drafts WHERE expires<=? OR day<>?", (time.time(), day.isoformat()))
            row = self.db.execute("SELECT history FROM drafts WHERE owner=? AND chat=? AND location=?", (owner, chat, location)).fetchone()
        return json.loads(row[0]) if row else None

    def save_draft(self, owner: int, chat: int, location: int, history: list[dict], day: date, ttl: int = 1800):
        with self.db:
            self.db.execute("INSERT INTO drafts VALUES (?,?,?,?,?,?) ON CONFLICT(owner,chat) DO UPDATE SET location=excluded.location,history=excluded.history,expires=excluded.expires,day=excluded.day", (owner, chat, location, json.dumps(history, ensure_ascii=False), time.time() + ttl, day.isoformat()))

    def clear_draft(self, owner: int, chat: int):
        with self.db:
            self.db.execute("DELETE FROM drafts WHERE owner=? AND chat=?", (owner, chat))

    def learn(self, owner: int, location: int, trigger: str, rule: str, kind: str, evidence_hash: str):
        location = 0  # правила пользователя едины для всех филиалов
        with self.db:
            existing = self.db.execute("SELECT rule FROM learned_rules WHERE owner=? AND location=? AND trigger=?", (owner, location, trigger)).fetchone()
            self.db.execute("INSERT INTO learned_rules(owner,location,trigger,rule,kind,evidence_hash,updated) VALUES (?,?,?,?,?,?,?) "
                            "ON CONFLICT(owner,location,trigger) DO UPDATE SET rule=excluded.rule,kind=excluded.kind,evidence_hash=excluded.evidence_hash,updated=excluded.updated",
                            (owner, location, trigger, rule, kind, evidence_hash, time.time()))
        return existing is None or existing[0] != rule

    def memories(self, owner: int, location: int, limit=100):
        location = 0
        rows = self.db.execute("SELECT id,trigger,rule,kind FROM learned_rules WHERE owner=? AND location=? ORDER BY updated DESC,id DESC LIMIT ?", (owner, location, limit)).fetchall()
        return [dict(zip(("id", "trigger", "rule", "kind"), row)) for row in rows]

    def forget(self, owner: int, location: int, identity: int | None = None):
        location = 0
        with self.db:
            if identity is None:
                return self.db.execute("DELETE FROM learned_rules WHERE owner=? AND location=?", (owner, location)).rowcount
            return self.db.execute("DELETE FROM learned_rules WHERE owner=? AND location=? AND id=?", (owner, location, identity)).rowcount

    def put_context(self, owner: int, chat: int, location: int, kind: str, body: dict, ttl: int = 900) -> str:
        key = uuid.uuid4().hex
        with self.db:
            self.db.execute("DELETE FROM contexts WHERE expires<=?", (time.time(),))
            self.db.execute("INSERT INTO contexts VALUES (?,?,?,?,?,?,?,'open')", (key, owner, chat, location, kind, json.dumps(body, ensure_ascii=False), time.time() + ttl))
        return key

    def context(self, key: str, owner: int, chat: int, location: int, kind: str, claim: bool = False) -> dict | None:
        with self.db:
            row = self.db.execute("SELECT body FROM contexts WHERE id=? AND owner=? AND chat=? AND location=? AND kind=? AND state='open' AND expires>?", (key, owner, chat, location, kind, time.time())).fetchone()
            if row is None:
                return None
            if claim:
                changed = self.db.execute("UPDATE contexts SET state='claimed' WHERE id=? AND state='open' AND expires>?", (key, time.time())).rowcount
                if changed != 1:
                    return None
        return json.loads(row[0])

    def select_appointment(self, owner: int, chat: int, location: int, body: dict):
        with self.db:
            self.db.execute("UPDATE plans SET state='superseded' WHERE owner=? AND chat=? AND state='pending'", (owner, chat))
            self.db.execute("DELETE FROM drafts WHERE owner=? AND chat=?", (owner, chat))
            self.db.execute("UPDATE contexts SET state='expired' WHERE owner=? AND chat=? AND kind IN ('card','no_show')", (owner, chat))
            self.db.execute("INSERT INTO selected_appointments VALUES (?,?,?,?,?) ON CONFLICT(owner,chat) DO UPDATE SET location=excluded.location,body=excluded.body,expires=excluded.expires", (owner, chat, location, json.dumps(body, ensure_ascii=False), time.time() + 1800))

    def get_selected_appointment(self, owner: int, chat: int, location: int) -> dict | None:
        with self.db:
            self.db.execute("DELETE FROM selected_appointments WHERE expires<=?", (time.time(),))
            row = self.db.execute("SELECT body FROM selected_appointments WHERE owner=? AND chat=? AND location=?", (owner, chat, location)).fetchone()
        return json.loads(row[0]) if row else None

    def clear_selected_appointment(self, owner: int, chat: int):
        with self.db:
            self.db.execute("DELETE FROM selected_appointments WHERE owner=? AND chat=?", (owner, chat))
            self.db.execute("UPDATE contexts SET state='expired' WHERE owner=? AND chat=? AND kind IN ('card','no_show')", (owner, chat))

    def invalidate_no_show(self, owner: int, chat: int):
        with self.db:
            self.db.execute("UPDATE contexts SET state='expired' WHERE owner=? AND chat=? AND kind='no_show'", (owner, chat))

    def put(self, owner: int, chat: int, report: str, plan: Plan, day: date, ttl: int = 1800) -> str:
        digest = hashlib.sha256((str(plan.location_id) + "|" + " ".join(report.split())).encode()).hexdigest()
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

    def result(self, location: int, appointment: int, step: int, body: dict):
        with self.db:
            self.db.execute("INSERT INTO execution_results VALUES (?,?,?,?)", (location, appointment, step, json.dumps(body)))

    def close(self):
        self.db.close()
