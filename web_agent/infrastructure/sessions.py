"""Transactional session persistence, adapted from conversation_store.py."""

from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading

from ..domain import NotFoundError, Session, UserError, timestamp


class SQLiteSessions:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._locks = [threading.RLock() for _ in range(64)]
        with self._connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise UserError("incompatibleStorage")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS sessions "
                       "(id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, payload TEXT NOT NULL)")
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _validate(session_id: str):
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise UserError("invalidSessionId")

    def lock(self, session_id: str):
        self._validate(session_id)
        return self._locks[int(session_id[:8], 16) % len(self._locks)]

    def create(self, session: Session | None = None) -> Session:
        session = session or Session()
        self._validate(session.id)
        with self._connect() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?)",
                       (session.id, session.updated_at, json.dumps(session.to_dict(), ensure_ascii=False)))
        return session

    def get(self, session_id: str) -> Session:
        self._validate(session_id)
        with self._connect() as db:
            row = db.execute("SELECT payload FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise NotFoundError("sessionNotFound")
        record = json.loads(row[0])
        record.setdefault("skill_mode", "manual" if record.get("skill_id") else "auto")
        session=Session(**record)
        session.invalidate_compaction()
        return session

    def save(self, session: Session) -> None:
        self._validate(session.id)
        session.invalidate_compaction()
        session.updated_at = timestamp()
        with self._connect() as db:
            count = db.execute("UPDATE sessions SET updated_at=?,payload=? WHERE id=?",
                               (session.updated_at, json.dumps(session.to_dict(), ensure_ascii=False), session.id)).rowcount
        if not count:
            raise NotFoundError("sessionNotFound")

    def recent(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("SELECT payload FROM sessions ORDER BY updated_at DESC").fetchall()
        result = []
        for row in rows:
            session = json.loads(row[0])
            if (session["turns"] or session["document_ids"] or session.get("pending_document_ids")
                    or session["title_custom"] or session.get("skill_id")):
                result.append({**{key: session[key] for key in ("id", "title", "title_custom", "updated_at")},
                               "turn_count": len(session["turns"])})
        return result

    def delete(self, session_id: str) -> None:
        self._validate(session_id)
        with self._connect() as db:
            count = db.execute("DELETE FROM sessions WHERE id=?", (session_id,)).rowcount
        if not count:
            raise NotFoundError("sessionNotFound")
