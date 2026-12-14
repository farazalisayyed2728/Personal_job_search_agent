from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg import Connection


if not os.getenv("VERCEL"):
    local_env = Path(__file__).resolve().parents[1] / ".env"
    if local_env.is_file():
        for line in local_env.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class PersistenceError(RuntimeError):
    pass


@contextmanager
def connection() -> Iterator[Connection]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise PersistenceError("DATABASE_URL must be configured for persistent storage")

    try:
        conn = psycopg.connect(database_url, connect_timeout=10)
    except psycopg.Error as error:
        raise PersistenceError("Could not connect to the configured PostgreSQL database") from error

    try:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_jobs (
                    job_id TEXT PRIMARY KEY,
                    data JSONB NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_users (
                    user_id BIGSERIAL PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    profile JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES jobhunt_users(user_id) ON DELETE CASCADE,
                    expires_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            conn.execute(
                """
                ALTER TABLE jobhunt_sessions
                ADD COLUMN IF NOT EXISTS user_id BIGINT
                REFERENCES jobhunt_users(user_id) ON DELETE CASCADE
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_login_attempts (
                    client_hash TEXT NOT NULL,
                    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_password_resets (
                    token_hash TEXT PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES jobhunt_users(user_id) ON DELETE CASCADE,
                    expires_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS jobhunt_password_resets_user_id_idx
                ON jobhunt_password_resets(user_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_user_jobs (
                    user_id BIGINT NOT NULL REFERENCES jobhunt_users(user_id) ON DELETE CASCADE,
                    job_id TEXT NOT NULL,
                    data JSONB NOT NULL,
                    PRIMARY KEY (user_id, job_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobhunt_run_locks (
                    lock_name TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            yield conn
    except psycopg.Error as error:
        raise PersistenceError("PostgreSQL operation failed") from error
