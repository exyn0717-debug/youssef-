"""Small SQLite store for Google users and their private study progress."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


MAX_PROGRESS_BYTES = 5 * 1024 * 1024


def empty_progress() -> dict[str, Any]:
    return {
        "completed": [],
        "savedQuestions": [],
        "savedLectures": [],
        "notes": {},
        "attempts": [],
        "tasks": [],
        "recent": [],
        "mistakes": [],
        "streak": {"count": 0, "last": ""},
        "examDate": "",
        "lang": "ar",
        "theme": "dark",
    }


class RevisionConflict(Exception):
    def __init__(self, revision: int, data: dict[str, Any]):
        super().__init__("progress revision conflict")
        self.revision = revision
        self.data = data


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    google_sub TEXT UNIQUE,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    username TEXT NOT NULL,
                    picture TEXT,
                    auth_provider TEXT NOT NULL DEFAULT 'google',
                    semester INTEGER NOT NULL DEFAULT 0,
                    program TEXT NOT NULL DEFAULT 'other',
                    must_change INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS progress (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL DEFAULT 0,
                    data TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _user(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": row["id"],
            "email": row["email"],
            "name": row["name"],
            "username": row["username"],
            "picture": row["picture"],
            "auth_provider": row["auth_provider"],
            "semester": row["semester"],
            "program": row["program"],
            "must_change": bool(row["must_change"]),
        }

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._user(row)

    def upsert_google_user(self, profile: dict[str, Any]) -> dict[str, Any]:
        """Create or update a verified Google identity without linking by email alone."""
        subject = str(profile.get("sub") or "").strip()
        email = str(profile.get("email") or "").strip().lower()
        if not subject or not email or len(email) > 254:
            raise ValueError("Google profile is missing a subject or email")
        if profile.get("email_verified") is not True:
            raise ValueError("Google email is not verified")
        name = (str(profile.get("name") or email.split("@", 1)[0] or "Student").strip()[:100] or "Student")
        picture = str(profile.get("picture") or "")[:2048]
        user_id = "google-" + hashlib.sha256(subject.encode("utf-8")).hexdigest()[:24]
        now = self._now()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM users WHERE google_sub = ? OR email = ?", (subject, email)
            ).fetchone()
            if existing and existing["google_sub"] != subject:
                raise ValueError("This email is already linked to another Google identity")
            if existing:
                connection.execute(
                    """
                    UPDATE users SET email = ?, name = ?, picture = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (email, name, picture, now, existing["id"]),
                )
                user_id = existing["id"]
            else:
                connection.execute(
                    """
                    INSERT INTO users
                        (id, google_sub, email, name, username, picture, auth_provider,
                         semester, program, must_change, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'google', 0, 'other', 0, ?, ?)
                    """,
                    (user_id, subject, email, name, email, picture, now, now),
                )
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        user = self._user(row)
        if user is None:  # pragma: no cover - defensive database invariant
            raise RuntimeError("user could not be loaded")
        return user

    def get_progress(self, user_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT revision, data FROM progress WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return {"revision": 0, "data": empty_progress()}
        try:
            data = json.loads(row["data"])
        except (TypeError, json.JSONDecodeError):
            data = empty_progress()
        return {"revision": row["revision"], "data": data if isinstance(data, dict) else empty_progress()}

    def put_progress(self, user_id: str, revision: int, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("progress data must be an object")
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_PROGRESS_BYTES:
            raise ValueError("progress data is too large")
        now = self._now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT revision, data FROM progress WHERE user_id = ?", (user_id,)
            ).fetchone()
            current_revision = row["revision"] if row else 0
            if revision != current_revision:
                current_data = (
                    json.loads(row["data"])
                    if row
                    else empty_progress()
                )
                raise RevisionConflict(current_revision, current_data)
            next_revision = current_revision + 1
            connection.execute(
                """
                INSERT INTO progress (user_id, revision, data, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    revision = excluded.revision,
                    data = excluded.data,
                    updated_at = excluded.updated_at
                """,
                (user_id, next_revision, encoded, now),
            )
        return {"revision": next_revision, "data": data}
