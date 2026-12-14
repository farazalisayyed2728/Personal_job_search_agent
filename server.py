from __future__ import annotations
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi import HTTPException

import os
from dotenv import load_dotenv

import json
import logging
import re
import subprocess
import sys
import secrets
import hashlib
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode, urlsplit

import yaml
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from psycopg.types.json import Jsonb

from jobhunt.persistence import PersistenceError, connection
from jobhunt import mailer
from jobhunt.store import Store


ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Job Hunt Agent", version="1.0")

SESSION_COOKIE = "jobhunt_session"
RUN_LOCK = threading.Lock()
PASSWORD_ITERATIONS = 600_000
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
logger = logging.getLogger(__name__)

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


class Credentials(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if len(normalized) > 254 or not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Enter a valid email address")
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 12 or len(value) > 128:
            raise ValueError("Password must be between 12 and 128 characters")
        return value


class EmailRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if len(normalized) > 254 or not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Enter a valid email address")
        return normalized


class PasswordReset(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 12 or len(value) > 128:
            raise ValueError("Password must be between 12 and 128 characters")
        return value


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    current_title: str = Field(default="", max_length=160)
    core_skills: list[str] = Field(default_factory=list, max_length=40)
    target_titles: list[str] = Field(default_factory=list, max_length=20)
    target_locations: list[str] = Field(default_factory=list, max_length=30)
    years_experience: float | None = Field(default=None, ge=0, le=80)
    domains: list[str] = Field(default_factory=list, max_length=40)
    notable_projects: list[str] = Field(default_factory=list, max_length=20)
    education: str = Field(default="", max_length=2000)
    seniority: str = Field(default="", max_length=80)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field cannot be empty")
        return cleaned

    @field_validator("current_title", "education", "seniority")
    @classmethod
    def trim_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("core_skills", "target_titles", "target_locations", "domains")
    @classmethod
    def trim_list(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip()[:100] for value in values if value.strip()]
        return list(dict.fromkeys(cleaned))

    @field_validator("notable_projects")
    @classmethod
    def trim_projects(cls, values: list[str]) -> list[str]:
        return [value.strip()[:2000] for value in values if value.strip()]


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, rounds, salt_hex, digest_hex = stored_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds)
        )
    except (ValueError, TypeError):
        return False
    return secrets.compare_digest(actual, expected)


_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password")


def attempt_key(request: Request, action: str) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    client = forwarded_for.split(",", 1)[0].strip()
    if not client:
        client = request.client.host if request.client else "unknown"
    return hashlib.sha256(f"{action}:{client}".encode()).hexdigest()


def check_auth_rate_limit(conn, client_hash: str) -> bool:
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
    return failures < 5


def create_session(conn, user_id: int) -> str:
    conn.execute("DELETE FROM jobhunt_sessions WHERE expires_at <= now()")
    token = secrets.token_urlsafe(32)
    conn.execute(
        """
        INSERT INTO jobhunt_sessions (token_hash, user_id, expires_at)
        VALUES (%s, %s, %s)
        """,
        (
            hashlib.sha256(token.encode()).hexdigest(),
            user_id,
            datetime.now(timezone.utc) + timedelta(hours=12),
        ),
    )
    return token


def require_auth(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    try:
        with connection() as conn:
            session = conn.execute(
                """
                SELECT user_id FROM jobhunt_sessions
                WHERE token_hash = %s AND expires_at > now() AND user_id IS NOT NULL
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
    return session[0]


def set_session_cookie(response: Response, token: str) -> None:
    secure = (
        os.getenv("VERCEL", "") != ""
        or os.getenv("COOKIE_SECURE", "false").lower() == "true"
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=60 * 60 * 12,
    )


def reset_link_base(request: Request) -> str:
    configured_url = (os.getenv("PUBLIC_APP_URL") or "").strip()
    if not configured_url and os.getenv("VERCEL"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PUBLIC_APP_URL must be configured for password recovery.",
        )
    base_url = configured_url or str(request.base_url)
    try:
        parsed = urlsplit(base_url)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PUBLIC_APP_URL must be a valid HTTP or HTTPS URL.",
        ) from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PUBLIC_APP_URL must be a valid HTTP or HTTPS URL.",
        )
    return f"{parsed.scheme}://{parsed.netloc}"


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(body: Credentials, response: Response, request: Request):
    client_hash = attempt_key(request, "register")
    token = None
    existing_email = False
    try:
        with connection() as conn:
            if not check_auth_rate_limit(conn, client_hash):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many attempts. Try again in a few minutes.",
                )
            profile = {
                "name": body.email.split("@", 1)[0],
                "current_title": "",
                "core_skills": [],
                "target_titles": [],
                "target_locations": [],
            }
            user = conn.execute(
                """
                INSERT INTO jobhunt_users (email, password_hash, profile)
                VALUES (%s, %s, %s)
                ON CONFLICT (email) DO NOTHING
                RETURNING user_id
                """,
                (body.email, hash_password(body.password), Jsonb(profile)),
            ).fetchone()
            if user:
                token = create_session(conn, user[0])
                conn.execute(
                    "DELETE FROM jobhunt_login_attempts WHERE client_hash = %s",
                    (client_hash,),
                )
            else:
                existing_email = True
                conn.execute(
                    "INSERT INTO jobhunt_login_attempts (client_hash) VALUES (%s)",
                    (client_hash,),
                )
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not create an account.",
        )
    set_session_cookie(response, token)
    return {"ok": True}


@app.post("/api/auth/forgot-password")
def forgot_password(body: EmailRequest, request: Request):
    try:
        mailer.password_reset_settings()
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    base_url = reset_link_base(request)
    client_hash = attempt_key(request, "password-reset-request")
    token_hash = None
    raw_token = None
    try:
        with connection() as conn:
            if not check_auth_rate_limit(conn, client_hash):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many attempts. Try again in a few minutes.",
                )
            conn.execute(
                "INSERT INTO jobhunt_login_attempts (client_hash) VALUES (%s)",
                (client_hash,),
            )
            conn.execute(
                "DELETE FROM jobhunt_password_resets WHERE expires_at <= now()"
            )
            user = conn.execute(
                "SELECT user_id FROM jobhunt_users WHERE email = %s",
                (body.email,),
            ).fetchone()
            if user:
                raw_token = secrets.token_urlsafe(32)
                token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
                conn.execute(
                    "DELETE FROM jobhunt_password_resets WHERE user_id = %s",
                    (user[0],),
                )
                conn.execute(
                    """
                    INSERT INTO jobhunt_password_resets (token_hash, user_id, expires_at)
                    VALUES (%s, %s, %s)
                    """,
                    (
                        token_hash,
                        user[0],
                        datetime.now(timezone.utc) + timedelta(minutes=30),
                    ),
                )
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error

    if raw_token and token_hash:
        reset_url = f"{base_url}/?{urlencode({'token': raw_token})}"
        try:
            mailer.send_password_reset(body.email, reset_url)
        except (OSError, smtplib.SMTPException):
            logger.exception("Could not send a password recovery email")
            try:
                with connection() as conn:
                    conn.execute(
                        "DELETE FROM jobhunt_password_resets WHERE token_hash = %s",
                        (token_hash,),
                    )
            except PersistenceError:
                logger.exception("Could not revoke an unsent password recovery token")

    return {
        "ok": True,
        "message": "If an account exists for that email, a password reset link will be sent.",
    }


@app.post("/api/auth/reset-password")
def reset_password(body: PasswordReset, request: Request):
    client_hash = attempt_key(request, "password-reset-complete")
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    try:
        with connection() as conn:
            if not check_auth_rate_limit(conn, client_hash):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many attempts. Try again in a few minutes.",
                )
            user = conn.execute(
                """
                WITH reset AS (
                    DELETE FROM jobhunt_password_resets
                    WHERE token_hash = %s AND expires_at > now()
                    RETURNING user_id
                )
                UPDATE jobhunt_users
                SET password_hash = %s
                WHERE user_id = (SELECT user_id FROM reset)
                RETURNING user_id
                """,
                (token_hash, hash_password(body.password)),
            ).fetchone()
            if not user:
                conn.execute(
                    "INSERT INTO jobhunt_login_attempts (client_hash) VALUES (%s)",
                    (client_hash,),
                )
            else:
                conn.execute(
                    "DELETE FROM jobhunt_password_resets WHERE user_id = %s",
                    (user[0],),
                )
                conn.execute(
                    "DELETE FROM jobhunt_sessions WHERE user_id = %s",
                    (user[0],),
                )
                conn.execute(
                    "DELETE FROM jobhunt_login_attempts WHERE client_hash = %s",
                    (client_hash,),
                )
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link is invalid or has expired.",
        )
    return {"ok": True, "message": "Password updated. Sign in with your new password."}


@app.post("/api/auth/login")
def login(body: Credentials, response: Response, request: Request):
    client_hash = attempt_key(request, "login")
    token = None
    invalid_credentials = False
    try:
        with connection() as conn:
            if not check_auth_rate_limit(conn, client_hash):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many attempts. Try again in a few minutes.",
                )
            user = conn.execute(
                "SELECT user_id, password_hash FROM jobhunt_users WHERE email = %s",
                (body.email,),
            ).fetchone()
            password_matches = verify_password(
                body.password,
                user[1] if user else _DUMMY_PASSWORD_HASH,
            )
            if not user or not password_matches:
                invalid_credentials = True
                conn.execute(
                    "INSERT INTO jobhunt_login_attempts (client_hash) VALUES (%s)",
                    (client_hash,),
                )
            else:
                token = create_session(conn, user[0])
                conn.execute(
                    "DELETE FROM jobhunt_login_attempts WHERE client_hash = %s",
                    (client_hash,),
                )
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if invalid_credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not create a session.",
        )
    set_session_cookie(response, token)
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
                WHERE token_hash = %s AND expires_at > now() AND user_id IS NOT NULL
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
    send_email: bool = False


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


def get_profile_data(user_id: int) -> dict:
    try:
        with connection() as conn:
            row = conn.execute(
                "SELECT profile FROM jobhunt_users WHERE user_id = %s",
                (user_id,),
            ).fetchone()
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not row:
        raise HTTPException(status_code=404, detail="Account not found")
    return row[0]


def get_account_email(user_id: int) -> str:
    try:
        with connection() as conn:
            row = conn.execute(
                "SELECT email FROM jobhunt_users WHERE user_id = %s",
                (user_id,),
            ).fetchone()
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not row:
        raise HTTPException(status_code=404, detail="Account not found")
    return row[0]


def user_search_filters(profile: dict) -> dict:
    titles = [
        re.escape(title)
        for title in profile.get("target_titles", [])
        if isinstance(title, str) and title.strip()
    ]
    titles.extend(
        [
            r"\b(back[\s-]?end)\b",
            r"\bsoftware\s+(developer|engineer|development engineer)\b",
            r"\bsde\b",
            r"\bpython\s+(developer|engineer)\b",
            r"\b(junior|jr\.?|entry[\s-]?level|graduate|intern)\b.*\b(backend|software|developer|engineer)\b",
        ]
    )
    return {
        "include_titles": list(dict.fromkeys(titles)),
        "locations": profile.get("target_locations", []),
        "exclude_titles": [
            r"\b(senior|sr\.?|lead|staff|principal|manager|director|vp|head of)\b"
        ],
    }


def get_store(user_id: int) -> Store:
    cfg = read_yaml(ROOT / "config.yaml", {})
    seen_setting = os.getenv(
        "JOBHUNT_SEEN_FILE",
        str(cfg.get("seen_file", "seen.json")),
    )
    try:
        return Store(seen_setting, user_id=user_id)
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error


@app.get("/api/profile")
def profile(user_id: int = Depends(require_auth)):
    return get_profile_data(user_id)


@app.put("/api/profile")
def update_profile(body: ProfileUpdate, user_id: int = Depends(require_auth)):
    profile_data = body.model_dump(exclude_unset=True)
    try:
        with connection() as conn:
            result = conn.execute(
                """
                UPDATE jobhunt_users
                SET profile = profile || %s
                WHERE user_id = %s
                RETURNING profile
                """,
                (Jsonb(profile_data), user_id),
            ).fetchone()
    except PersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    if not result:
        raise HTTPException(status_code=404, detail="Account not found")
    return result[0]


@app.get("/api/dashboard")
def dashboard(user_id: int = Depends(require_auth)):
    cfg = read_yaml(ROOT / "config.yaml", {})
    tracker = get_store(user_id).data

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

    profile_data = get_profile_data(user_id)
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
def update_applied(
    job_id: str,
    body: AppliedRequest,
    user_id: int = Depends(require_auth),
):
    store = get_store(user_id)
    if not store.mark_applied(job_id, body.applied):
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True, "job_id": job_id, "applied": body.applied}


@app.post("/api/run")
def run_agent(body: RunRequest, user_id: int = Depends(require_auth)):
    if not RUN_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A job-search run is already in progress")
    database_lock_owner = None
    cmd = [sys.executable, "-m", "jobhunt", "run"]
    try:
        if body.mode == "mock":
            cmd.extend(["--mock", "--scorer", "keyword"])
        if body.no_draft:
            cmd.append("--no-draft")
        if body.limit is not None:
            if body.limit < 1 or body.limit > 25:
                raise HTTPException(status_code=422, detail="limit must be between 1 and 25")
            cmd.extend(["--limit", str(body.limit)])

        profile = get_profile_data(user_id)
        if (
            not profile.get("current_title")
            or not profile.get("core_skills")
            or not profile.get("target_titles")
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Add your current role, core skills, and target roles before running a search.",
            )
        recipient_email = None
        if body.send_email:
            if body.mode != "live":
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Email delivery is available for live searches only.",
                )
            if not os.getenv("SMTP_USER") or not os.getenv("SMTP_PASS"):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="SMTP_USER and SMTP_PASS must be configured to send email.",
                )
            recipient_email = get_account_email(user_id)
            cmd.append("--send")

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
        run_env["JOBHUNT_USER_ID"] = str(user_id)
        run_env["JOBHUNT_PROFILE_JSON"] = json.dumps(profile)
        if recipient_email:
            run_env["MAIL_TO"] = recipient_email
        run_env["JOBHUNT_USER_FILTERS_JSON"] = json.dumps(
            user_search_filters(profile)
        )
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


# Frontend production build
FRONTEND_DIST = ROOT / "frontend" / "dist"


if FRONTEND_DIST.exists():

    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):

        if full_path.startswith("api/"):
            raise HTTPException(
                status_code=404,
                detail="API endpoint not found",
            )

        requested_file = (FRONTEND_DIST / full_path).resolve()

        if (
            requested_file.is_relative_to(FRONTEND_DIST.resolve())
            and requested_file.is_file()
        ):
            return FileResponse(requested_file)

        return FileResponse(FRONTEND_DIST / "index.html")