from __future__ import annotations

import json
import os
import subprocess
import sys
import secrets
import hashlib
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import yaml
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from jobhunt.persistence import PersistenceError, connection
from jobhunt.store import Store

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Job Hunt Agent", version="1.0")

AUTH_PASSWORD = os.getenv("JOBHUNT_PASSWORD", "").strip()
SESSION_COOKIE = "jobhunt_session"
RUN_LOCK = threading.Lock()

allowed_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    password: str


def require_auth(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if not AUTH_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JOBHUNT_PASSWORD is not configured",
        )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    try:
        with connection() as conn:
            session = conn.execute(
                """
                SELECT 1 FROM jobhunt_sessions
                WHERE token_hash = %s AND expires_at > now()
                """,
                (hashlib.sha256(token.encode()).hexdigest(),),
            ).fetchone()
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return token


@app.post("/api/auth/login")
def login(body: LoginRequest, response: Response, request: Request):
    if not AUTH_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JOBHUNT_PASSWORD is not configured",
        )
    client = request.client.host if request.client else "unknown"
    client_hash = hashlib.sha256(client.encode()).hexdigest()
    token = None
    try:
        with connection() as conn:
            conn.execute(
                "DELETE FROM jobhunt_login_attempts WHERE attempted_at < now() - interval '5 minutes'"
            )
            failures = conn.execute(
                """
                SELECT count(*) FROM jobhunt_login_attempts
                WHERE client_hash = %s AND attempted_at > now() - interval '5 minutes'
                """,
                (client_hash,),
            ).fetchone()[0]
            if failures >= 5:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many login attempts",
                )
            if not secrets.compare_digest(body.password, AUTH_PASSWORD):
                conn.execute(
                    "INSERT INTO jobhunt_login_attempts (client_hash) VALUES (%s)",
                    (client_hash,),
                )
            else:
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "DELETE FROM jobhunt_login_attempts WHERE client_hash = %s",
                    (client_hash,),
                )
                conn.execute(
                    """
                    INSERT INTO jobhunt_sessions (token_hash, expires_at)
                    VALUES (%s, %s)
                    """,
                    (
                        hashlib.sha256(token.encode()).hexdigest(),
                        datetime.now(timezone.utc) + timedelta(hours=12),
                    ),
                )
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password",
        )
    secure = (
        os.getenv("RENDER", "") != ""
        or os.getenv("VERCEL", "") != ""
        or os.getenv("COOKIE_SECURE", "false").lower() == "true"
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",
        max_age=60 * 60 * 12,
    )
    return {"ok": True}


@app.get("/api/auth/status")
def auth_status(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return {"authenticated": False}
    try:
        with connection() as conn:
            session = conn.execute(
                """
                SELECT 1 FROM jobhunt_sessions
                WHERE token_hash = %s AND expires_at > now()
                """,
                (hashlib.sha256(token.encode()).hexdigest(),),
            ).fetchone()
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    return {"authenticated": bool(session)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            with connection() as conn:
                conn.execute(
                    "DELETE FROM jobhunt_sessions WHERE token_hash = %s",
                    (hashlib.sha256(token.encode()).hexdigest(),),
                )
        except PersistenceError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError):
            return default
    except OSError:
        return default


def read_yaml(path: Path, default):
    if not path.exists():
        return default
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or default
    except (yaml.YAMLError, OSError):
        return default


class AppliedRequest(BaseModel):
    applied: bool = True


class RunRequest(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    limit: int | None = None
    no_draft: bool = False
    send_email: bool = True


@app.get("/api/health")
def health():
    if os.getenv("DATABASE_URL") or os.getenv("VERCEL"):
        try:
            with connection() as conn:
                conn.execute("SELECT 1")
        except PersistenceError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
    return {"ok": True, "service": "jobhunt-api"}


def get_profile_data() -> dict:
    profile_json = os.getenv("JOBHUNT_PROFILE_JSON")
    if profile_json:
        try:
            data = json.loads(profile_json)
        except json.JSONDecodeError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="JOBHUNT_PROFILE_JSON is not valid JSON",
            ) from error
        if not isinstance(data, dict):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="JOBHUNT_PROFILE_JSON must contain a JSON object",
            )
        return data
    if os.getenv("VERCEL"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JOBHUNT_PROFILE_JSON is not configured",
        )

    cfg = read_yaml(ROOT / "config.yaml", {})
    profile_setting = os.getenv(
        "JOBHUNT_PROFILE_FILE",
        str(cfg.get("profile_file", "profile.json")),
    )
    profile_path = Path(profile_setting)
    if not profile_path.is_absolute():
        profile_path = ROOT / profile_path
    data = read_json(profile_path, {})
    return data or read_json(ROOT / "profile.example.json", {})


def get_store() -> Store:
    cfg = read_yaml(ROOT / "config.yaml", {})
    seen_setting = os.getenv(
        "JOBHUNT_SEEN_FILE",
        str(cfg.get("seen_file", "seen.json")),
    )
    try:
        return Store(seen_setting)
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error


@app.get("/api/profile")
def profile(_auth: str = Depends(require_auth)):
    return get_profile_data()


@app.get("/api/dashboard")
def dashboard(_auth: str = Depends(require_auth)):
    cfg = read_yaml(ROOT / "config.yaml", {})
    tracker = get_store().data

    rows = []
    for job_id, row in tracker.items():
        rows.append({"job_id": job_id, **row})
    rows.sort(key=lambda row: row.get("first_seen", ""), reverse=True)

    applied = sum(1 for row in rows if row.get("applied"))
    emailed = sum(1 for row in rows if row.get("emailed"))
    avg_score = (
        round(sum(float(row.get("score") or 0) for row in rows) / len(rows), 1)
        if rows
        else 0
    )

    profile_data = get_profile_data()
    companies = read_yaml(ROOT / "companies.yaml", {}).get("companies", [])
    return {
        "profile": profile_data,
        "jobs": rows,
        "stats": {
            "tracked": len(rows),
            "emailed": emailed,
            "applied": applied,
            "average_score": avg_score,
            "boards": len(companies),
        },
        "config": {
            "score_threshold": cfg.get("score_threshold", 7.0),
            "max_per_digest": cfg.get("max_per_digest", 5),
            "filters": cfg.get("filters", {}),
        },
    }


@app.patch("/api/jobs/{job_id}")
def update_applied(job_id: str, body: AppliedRequest, _auth: str = Depends(require_auth)):
    store = get_store()
    if not store.mark_applied(job_id, body.applied):
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True, "job_id": job_id, "applied": body.applied}


@app.post("/api/run")
def run_agent(body: RunRequest, _auth: str = Depends(require_auth)):
    if not RUN_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A job-search run is already in progress")
    database_lock_owner = None
    cmd = [sys.executable, "-m", "jobhunt", "run"]
    try:
        if body.mode == "mock":
            cmd.extend(["--mock", "--scorer", "keyword"])
        if body.no_draft:
            cmd.append("--no-draft")
        if body.send_email and body.mode == "live":
            cmd.append("--send")
        if body.limit is not None:
            if body.limit < 1 or body.limit > 25:
                raise HTTPException(status_code=422, detail="limit must be between 1 and 25")
            cmd.extend(["--limit", str(body.limit)])

        if os.getenv("DATABASE_URL") or os.getenv("VERCEL"):
            database_lock_owner = secrets.token_urlsafe(24)
            try:
                with connection() as conn:
                    acquired = conn.execute(
                        """
                        INSERT INTO jobhunt_run_locks (lock_name, owner, expires_at)
                        VALUES ('jobhunt-run', %s, now() + interval '10 minutes')
                        ON CONFLICT (lock_name) DO UPDATE
                        SET owner = EXCLUDED.owner, expires_at = EXCLUDED.expires_at
                        WHERE jobhunt_run_locks.expires_at <= now()
                        RETURNING owner
                        """,
                        (database_lock_owner,),
                    ).fetchone()
            except PersistenceError as error:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(error),
                ) from error
            if not acquired:
                database_lock_owner = None
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A job-search run is already in progress",
                )

        run_env = os.environ.copy()
        if os.getenv("VERCEL"):
            run_env["JOBHUNT_DIGEST_FILE"] = "/tmp/jobhunt-digest.html"
            run_env["JOBHUNT_TRACKER_CSV"] = "/tmp/jobhunt-tracker.csv"
        try:
            result = subprocess.run(
                cmd,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=240,
                env=run_env,
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=504, detail="Agent run timed out")

        return {
            "ok": result.returncode == 0,
            "exit_code": result.returncode,
            "output": (result.stdout + "\n" + result.stderr).strip(),
        }
    finally:
        if database_lock_owner:
            try:
                with connection() as conn:
                    conn.execute(
                        """
                        DELETE FROM jobhunt_run_locks
                        WHERE lock_name = 'jobhunt-run' AND owner = %s
                        """,
                        (database_lock_owner,),
                    )
            except PersistenceError as error:
                RUN_LOCK.release()
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(error),
                ) from error
        RUN_LOCK.release()


FRONTEND_DIST = ROOT / "frontend" / "dist"


@app.get("/", include_in_schema=False)
def frontend():
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404, detail="Frontend build not found")
    return FileResponse(index)


if (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )
