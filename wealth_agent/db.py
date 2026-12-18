"""SQLite persistence for sessions, artifacts, messages, and audit events.

Business data lives in wealth_agent.db.  LangGraph's own graph checkpoints live
in a separate file (checkpoints.db) managed by AsyncSqliteSaver.

The interface stays small so replacing SQLite with Postgres later does not
touch the agent graph.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # LangGraph runs sync nodes in worker threads, so the connection must
        # be usable across threads; a lock serialises our own transactions.
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self._init_schema()

    # ── schema ──
    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                client_name TEXT NOT NULL,
                status TEXT NOT NULL,
                input_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                name TEXT NOT NULL,
                version INTEGER NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                trace_id TEXT NOT NULL,
                event TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE INDEX IF NOT EXISTS idx_messages_session
                ON messages(session_id, id);
            CREATE INDEX IF NOT EXISTS idx_artifacts_session
                ON artifacts(session_id, id);
            CREATE INDEX IF NOT EXISTS idx_audit_session
                ON audit(session_id, id);

            CREATE TABLE IF NOT EXISTS triggers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                rule_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_fired_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS companion_runs (
                trigger_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                trigger_type TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_companion_runs_session
                ON companion_runs(session_id);

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                display_name TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS auth_tokens (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            """
        )
        # L0 incremental migration (keeps old databases usable).
        self._ensure_column("sessions", "client_id", "TEXT")
        self._ensure_column("sessions", "workflow_type", "TEXT")
        self._ensure_column("sessions", "thread_id", "TEXT")
        self._ensure_column("artifacts", "skill_id", "TEXT")
        self._ensure_column("artifacts", "skill_version", "TEXT")
        self._ensure_column("artifacts", "status", "TEXT DEFAULT 'approved'")
        self._ensure_column("artifacts", "parent_ids", "TEXT")
        self._ensure_column("artifacts", "model", "TEXT")
        self._ensure_column("artifacts", "trace_id", "TEXT")
        self._ensure_column("audit", "agent", "TEXT")
        self._ensure_column("audit", "parent_trace_id", "TEXT")
        self.conn.commit()

    def _ensure_column(self, table: str, column: str, ddl: str) -> None:
        cols = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    # ── sessions ──
    def create_session(
        self,
        client_name: str,
        input_data: dict,
        *,
        workflow_type: str | None = None,
        thread_id: str | None = None,
        client_id: str | None = None,
    ) -> str:
        session_id = (
            "S-"
            + datetime.now().strftime("%Y%m%d-%H%M%S")
            + "-"
            + uuid.uuid4().hex[:4].upper()
        )
        ts = _now()
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO sessions
                    (id, client_name, status, input_json, created_at, updated_at,
                     client_id, workflow_type, thread_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    client_name,
                    "running",
                    json.dumps(input_data, ensure_ascii=False),
                    ts,
                    ts,
                    client_id,
                    workflow_type,
                    thread_id or session_id,
                ),
            )
            self.conn.commit()
        return session_id

    def save_message(self, session_id: str, role: str, content: str) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO messages (session_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, role, content, _now()),
            )
            self.conn.commit()

    def save_artifact(
        self,
        session_id: str,
        name: str,
        data: dict,
        *,
        status: str = "approved",
        skill_id: str | None = None,
        skill_version: str | None = None,
        parent_ids: list[int] | None = None,
        model: str | None = None,
        trace_id: str | None = None,
    ) -> int:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT COALESCE(MAX(version), 0) AS v
                FROM artifacts
                WHERE session_id = ? AND name = ?
                """,
                (session_id, name),
            ).fetchone()
            version = int(row["v"]) + 1
            # New version supersedes all previous versions of the same artifact.
            self.conn.execute(
                "UPDATE artifacts SET status = 'superseded' WHERE session_id = ? AND name = ?",
                (session_id, name),
            )
            self.conn.execute(
                """
                INSERT INTO artifacts
                    (session_id, name, version, data_json, created_at,
                     skill_id, skill_version, status, parent_ids, model, trace_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    name,
                    version,
                    json.dumps(data, ensure_ascii=False),
                    _now(),
                    skill_id,
                    skill_version,
                    status,
                    json.dumps(parent_ids) if parent_ids is not None else None,
                    model,
                    trace_id,
                ),
            )
            self.conn.commit()
        return version

    def set_latest_artifact_status(self, session_id: str, name: str, status: str) -> None:
        with self._lock:
            self.conn.execute(
                """
                UPDATE artifacts SET status = ?
                WHERE session_id = ? AND name = ?
                  AND version = (
                      SELECT MAX(version) FROM artifacts
                      WHERE session_id = ? AND name = ?
                  )
                """,
                (status, session_id, name, session_id, name),
            )
            self.conn.commit()

    def update_latest_artifact_data(self, session_id: str, name: str, data: dict) -> None:
        """Overwrite the latest artifact payload in place (e.g. disclosure injection)."""
        with self._lock:
            self.conn.execute(
                """
                UPDATE artifacts SET data_json = ?
                WHERE session_id = ? AND name = ?
                  AND version = (
                      SELECT MAX(version) FROM artifacts
                      WHERE session_id = ? AND name = ?
                  )
                """,
                (
                    json.dumps(data, ensure_ascii=False),
                    session_id,
                    name,
                    session_id,
                    name,
                ),
            )
            self.conn.commit()

    def get_latest_artifact(self, session_id: str, name: str) -> dict | None:
        for artifact in self.get_artifacts(session_id):
            if artifact["name"] == name:
                return artifact
        return None

    def log(
        self,
        session_id: str,
        trace_id: str,
        event: str,
        payload: dict,
        *,
        agent: str | None = None,
        parent_trace_id: str | None = None,
    ) -> None:
        resolved_agent = agent
        if resolved_agent is None and isinstance(payload, dict):
            resolved_agent = payload.get("agent")
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO audit
                    (session_id, trace_id, event, payload_json, created_at, agent, parent_trace_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    trace_id,
                    event,
                    json.dumps(payload, ensure_ascii=False, default=str),
                    _now(),
                    resolved_agent,
                    parent_trace_id,
                ),
            )
            self.conn.commit()

    def update_session_status(self, session_id: str, status: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE sessions SET status = ?, updated_at = ? WHERE id = ?",
                (status, _now(), session_id),
            )
            self.conn.commit()

    # ── companion runs & triggers (L4) ──
    def create_companion_run(
        self, trigger_id: str, session_id: str, thread_id: str, trigger_type: str
    ) -> bool:
        """Insert a run row; returns False if trigger_id already exists (idempotency)."""
        ts = _now()
        with self._lock:
            cur = self.conn.execute(
                """
                INSERT OR IGNORE INTO companion_runs
                    (trigger_id, session_id, thread_id, trigger_type, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'running', ?, ?)
                """,
                (trigger_id, session_id, thread_id, trigger_type, ts, ts),
            )
            self.conn.commit()
            return cur.rowcount > 0

    def update_companion_run_status(self, trigger_id: str, status: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE companion_runs SET status = ?, updated_at = ? WHERE trigger_id = ?",
                (status, _now(), trigger_id),
            )
            self.conn.commit()

    def get_companion_run(self, trigger_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM companion_runs WHERE trigger_id = ?", (trigger_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_companion_runs(self, session_id: str | None = None, limit: int = 50) -> list[dict]:
        if session_id:
            rows = self.conn.execute(
                "SELECT * FROM companion_runs WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM companion_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def add_trigger(self, session_id: str, kind: str, rule: dict, enabled: bool = True) -> int:
        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO triggers (session_id, kind, rule_json, enabled, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    kind,
                    json.dumps(rule, ensure_ascii=False),
                    1 if enabled else 0,
                    _now(),
                ),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def _trigger_row_to_dict(self, row: sqlite3.Row) -> dict:
        data = dict(row)
        data["rule"] = json.loads(data.pop("rule_json"))
        data["enabled"] = bool(data["enabled"])
        return data

    def list_triggers(self, session_id: str | None = None) -> list[dict]:
        if session_id:
            rows = self.conn.execute(
                "SELECT * FROM triggers WHERE session_id = ? ORDER BY id DESC", (session_id,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM triggers ORDER BY id DESC").fetchall()
        return [self._trigger_row_to_dict(row) for row in rows]

    def get_trigger(self, trigger_id: int) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM triggers WHERE id = ?", (trigger_id,)
        ).fetchone()
        return self._trigger_row_to_dict(row) if row else None

    def set_trigger_enabled(self, trigger_id: int, enabled: bool) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE triggers SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, trigger_id),
            )
            self.conn.commit()

    def touch_trigger(self, trigger_id: int) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE triggers SET last_fired_at = ? WHERE id = ?",
                (_now(), trigger_id),
            )
            self.conn.commit()

    # ── users & auth tokens (L5) ──
    def create_user(self, username: str, password_hash: str, role: str, display_name: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO users (username, password_hash, role, display_name, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, password_hash, role, display_name, _now()),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def count_users(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
        return int(row["c"])

    def get_user_by_username(self, username: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        return dict(row) if row else None

    def get_user_by_id(self, user_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def list_users(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, username, role, display_name, created_at FROM users ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]

    def add_auth_token(self, token: str, user_id: int, expires_at: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO auth_tokens (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token, user_id, _now(), expires_at),
            )
            self.conn.commit()

    def get_user_by_token(self, token: str) -> dict | None:
        if not token:
            return None
        row = self.conn.execute(
            """
            SELECT u.id, u.username, u.role, u.display_name
            FROM auth_tokens t JOIN users u ON u.id = t.user_id
            WHERE t.token = ? AND t.expires_at > ?
            """,
            (token, _now()),
        ).fetchone()
        return dict(row) if row else None

    def delete_auth_token(self, token: str) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM auth_tokens WHERE token = ?", (token,))
            self.conn.commit()

    # ── queries ──
    def list_sessions(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT id, client_name, status, workflow_type, created_at, updated_at
            FROM sessions
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_session(self, session_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["input"] = json.loads(data.pop("input_json"))
        return data

    def get_artifacts(self, session_id: str) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT name, version, data_json, created_at,
                   skill_id, skill_version, status, parent_ids, model, trace_id
            FROM artifacts
            WHERE session_id = ?
            ORDER BY id DESC
            """,
            (session_id,),
        ).fetchall()
        return [
            {
                "name": row["name"],
                "version": row["version"],
                "created_at": row["created_at"],
                "skill_id": row["skill_id"],
                "skill_version": row["skill_version"],
                "status": row["status"],
                "parent_ids": json.loads(row["parent_ids"]) if row["parent_ids"] else None,
                "model": row["model"],
                "trace_id": row["trace_id"],
                "data": json.loads(row["data_json"]),
            }
            for row in rows
        ]

    def get_audit(self, session_id: str) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT trace_id, event, payload_json, created_at, agent, parent_trace_id
            FROM audit
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            {
                "trace_id": row["trace_id"],
                "event": row["event"],
                "created_at": row["created_at"],
                "agent": row["agent"],
                "parent_trace_id": row["parent_trace_id"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in rows
        ]

    def close(self) -> None:
        self.conn.close()
