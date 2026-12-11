"""seen.json doubles as the dedupe index AND the application tracker."""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

from .fetch import Job
from .persistence import PersistenceError, connection


class Store:
    def __init__(self, path: str | Path = "seen.json", user_id: int | None = None):
        self.path = Path(path)
        self.data: dict[str, dict] = {}
        self.database = bool(os.getenv("DATABASE_URL"))
        self.user_id = user_id
        if self.database:
            self._load_database()
        elif os.getenv("VERCEL"):
            raise PersistenceError("DATABASE_URL must be configured for persistent storage")
        elif self.path.exists():
            try:
                self.data = json.loads(self.path.read_text())
            except json.JSONDecodeError:
                print(f"  ! {self.path} corrupt, starting fresh")

    def _load_database(self) -> None:
        with connection() as conn:
            if self.user_id is None:
                rows = conn.execute(
                    "SELECT job_id, data FROM jobhunt_jobs"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT job_id, data FROM jobhunt_user_jobs WHERE user_id = %s",
                    (self.user_id,),
                ).fetchall()
        self.data = {job_id: row for job_id, row in rows}

    def unseen(self, jobs: list[Job]) -> list[Job]:
        return [j for j in jobs if j.job_id not in self.data]

    def record(self, jobs: list[Job], emailed: bool) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        new_rows = []
        for j in jobs:
            row = {
                "first_seen": now,
                "company": j.company,
                "title": j.title,
                "location": j.location,
                "url": j.url,
                "score": j.score,
                "reason": j.reason,
                "emailed": emailed,
                "applied": False,
                "applied_on": None,
            }
            if j.job_id not in self.data:
                self.data[j.job_id] = row
                new_rows.append((j.job_id, row))
        if self.database:
            if new_rows:
                with connection() as conn:
                    with conn.cursor() as cursor:
                        if self.user_id is None:
                            cursor.executemany(
                                """
                                INSERT INTO jobhunt_jobs (job_id, data)
                                VALUES (%s, %s)
                                ON CONFLICT (job_id) DO NOTHING
                                """,
                                [(job_id, Jsonb(row)) for job_id, row in new_rows],
                            )
                        else:
                            cursor.executemany(
                                """
                                INSERT INTO jobhunt_user_jobs (user_id, job_id, data)
                                VALUES (%s, %s, %s)
                                ON CONFLICT (user_id, job_id) DO NOTHING
                                """,
                                [
                                    (self.user_id, job_id, Jsonb(row))
                                    for job_id, row in new_rows
                                ],
                            )
        else:
            self.save()

    def mark_applied(self, job_id: str, applied: bool = True) -> bool:
        if job_id not in self.data:
            return False
        applied_on = (
            datetime.now(timezone.utc).isoformat(timespec="seconds")
            if applied
            else None
        )
        self.data[job_id]["applied"] = applied
        self.data[job_id]["applied_on"] = applied_on
        if self.database:
            with connection() as conn:
                if self.user_id is None:
                    conn.execute(
                        """
                        UPDATE jobhunt_jobs
                        SET data = jsonb_set(
                            jsonb_set(data, '{applied}', %s::jsonb, true),
                            '{applied_on}', %s::jsonb, true
                        )
                        WHERE job_id = %s
                        """,
                        (Jsonb(applied), Jsonb(applied_on), job_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobhunt_user_jobs
                        SET data = jsonb_set(
                            jsonb_set(data, '{applied}', %s::jsonb, true),
                            '{applied_on}', %s::jsonb, true
                        )
                        WHERE user_id = %s AND job_id = %s
                        """,
                        (Jsonb(applied), Jsonb(applied_on), self.user_id, job_id),
                    )
        else:
            self.save()
        return True

    def stats(self) -> dict:
        return {
            "tracked": len(self.data),
            "emailed": sum(1 for v in self.data.values() if v.get("emailed")),
            "applied": sum(1 for v in self.data.values() if v.get("applied")),
        }

    def export_csv(self, path: str | Path = "out/tracker.csv") -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        cols = ["first_seen", "company", "title", "location", "score",
                "reason", "applied", "applied_on", "url"]
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["job_id"] + cols, extrasaction="ignore")
            w.writeheader()
            for jid, row in sorted(self.data.items(),
                                   key=lambda kv: kv[1].get("first_seen", ""), reverse=True):
                w.writerow({"job_id": jid, **row})
        return path

    def save(self) -> None:
        if self.database:
            with connection() as conn:
                with conn.cursor() as cursor:
                    if self.user_id is None:
                        cursor.executemany(
                            """
                            INSERT INTO jobhunt_jobs (job_id, data)
                            VALUES (%s, %s)
                            ON CONFLICT (job_id) DO UPDATE SET data = EXCLUDED.data
                            """,
                            [(job_id, Jsonb(row)) for job_id, row in self.data.items()],
                        )
                    else:
                        cursor.executemany(
                            """
                            INSERT INTO jobhunt_user_jobs (user_id, job_id, data)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (user_id, job_id)
                            DO UPDATE SET data = EXCLUDED.data
                            """,
                            [
                                (self.user_id, job_id, Jsonb(row))
                                for job_id, row in self.data.items()
                            ],
                        )
        else:
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False))
