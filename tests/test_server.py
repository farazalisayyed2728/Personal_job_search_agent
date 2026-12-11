import json
import re

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import server
from jobhunt.persistence import PersistenceError
from jobhunt.store import Store


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeAuthDatabase:
    def __init__(self):
        self.users = {}
        self.sessions = {}
        self.attempts = {}
        self.next_user_id = 1

    def connect(self):
        return FakeAuthConnection(self)


class FakeAuthConnection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=()):
        sql = " ".join(query.split())
        if sql.startswith("DELETE FROM jobhunt_login_attempts WHERE attempted_at"):
            return FakeResult()
        if sql.startswith("SELECT count(*) FROM jobhunt_login_attempts"):
            return FakeResult((len(self.database.attempts.get(params[0], [])),))
        if sql.startswith("INSERT INTO jobhunt_users"):
            email, password_hash, profile = params
            if email in self.database.users:
                return FakeResult()
            user_id = self.database.next_user_id
            self.database.next_user_id += 1
            self.database.users[email] = (
                user_id,
                password_hash,
                getattr(profile, "obj", profile),
                email,
            )
            return FakeResult((user_id,))
        if sql.startswith("DELETE FROM jobhunt_sessions WHERE expires_at"):
            return FakeResult()
        if sql.startswith("INSERT INTO jobhunt_run_locks"):
            return FakeResult((params[0],))
        if sql.startswith("DELETE FROM jobhunt_run_locks"):
            return FakeResult()
        if sql.startswith("INSERT INTO jobhunt_sessions"):
            token_hash, user_id, _expires_at = params
            self.database.sessions[token_hash] = user_id
            return FakeResult()
        if sql.startswith("DELETE FROM jobhunt_login_attempts WHERE client_hash"):
            self.database.attempts.pop(params[0], None)
            return FakeResult()
        if sql.startswith("INSERT INTO jobhunt_login_attempts"):
            self.database.attempts.setdefault(params[0], []).append(True)
            return FakeResult()
        if sql.startswith("SELECT user_id, password_hash FROM jobhunt_users"):
            user = self.database.users.get(params[0])
            return FakeResult((user[0], user[1]) if user else None)
        if sql.startswith("SELECT email FROM jobhunt_users"):
            user = next(
                (user for user in self.database.users.values() if user[0] == params[0]),
                None,
            )
            return FakeResult((user[3],) if user else None)
        if sql.startswith("SELECT 1 FROM jobhunt_sessions"):
            return FakeResult((1,) if params[0] in self.database.sessions else None)
        if sql.startswith("SELECT user_id FROM jobhunt_sessions"):
            user_id = self.database.sessions.get(params[0])
            return FakeResult((user_id,) if user_id else None)
        if sql.startswith("DELETE FROM jobhunt_sessions"):
            self.database.sessions.pop(params[0], None)
            return FakeResult()
        if sql.startswith("SELECT profile FROM jobhunt_users"):
            user = next(
                (user for user in self.database.users.values() if user[0] == params[0]),
                None,
            )
            return FakeResult((user[2],) if user else None)
        if sql.startswith("UPDATE jobhunt_users SET profile = profile ||"):
            profile, user_id = params
            email = next(
                (key for key, user in self.database.users.items() if user[0] == user_id),
                None,
            )
            if email is None:
                return FakeResult()
            user = self.database.users[email]
            merged = {**user[2], **getattr(profile, "obj", profile)}
            self.database.users[email] = (user[0], user[1], merged, user[3])
            return FakeResult((merged,))
        raise AssertionError(f"Unexpected query: {sql}")


def test_frontend_serves_built_index(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<html>dashboard</html>", encoding="utf-8")
    monkeypatch.setattr(server, "FRONTEND_DIST", tmp_path)

    response = TestClient(server.app).get("/")

    assert response.status_code == 200
    assert "dashboard" in response.text


def test_vercel_health_reports_database_failure(monkeypatch):
    def unavailable():
        raise server.PersistenceError("database unavailable")

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(server, "connection", unavailable)

    with pytest.raises(HTTPException) as error:
        server.health()

    assert error.value.status_code == 503


def test_vercel_store_requires_database(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(PersistenceError, match="DATABASE_URL"):
        Store(tmp_path / "seen.json")


def test_database_store_is_scoped_to_account(monkeypatch, tmp_path):
    import jobhunt.store as store_module

    rows_by_user = {
        1: [("job-a", {"title": "First user's job"})],
        2: [("job-b", {"title": "Second user's job"})],
    }

    class Connection:
        def __init__(self, user_id):
            self.user_id = user_id

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params):
            assert "FROM jobhunt_user_jobs WHERE user_id = %s" in query
            assert params == (self.user_id,)

            class Result:
                def fetchall(self):
                    return rows_by_user[self_user_id]

            self_user_id = self.user_id
            return Result()

    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr(
        store_module,
        "connection",
        lambda: Connection(current_user_id[0]),
    )
    current_user_id = [1]
    first = Store(tmp_path / "seen.json", user_id=1)
    current_user_id[0] = 2
    second = Store(tmp_path / "seen.json", user_id=2)

    assert list(first.data) == ["job-a"]
    assert list(second.data) == ["job-b"]


def test_search_filters_include_related_entry_level_roles():
    filters = server.user_search_filters(
        {
            "target_titles": ["Python Developer", "Backend Engineer"],
            "target_locations": ["India", "Remote"],
        }
    )

    for title in (
        "Python Developer",
        "Junior Backend Developer",
        "Software Development Engineer",
        "SDE II",
    ):
        assert any(re.search(pattern, title, re.I) for pattern in filters["include_titles"])
    assert filters["locations"] == ["India", "Remote"]
    assert any(re.search(pattern, "Senior Backend Engineer", re.I) for pattern in filters["exclude_titles"])


def test_run_rejects_zero_limit_without_starting_pipeline(monkeypatch):
    monkeypatch.setattr(
        server.subprocess, "run",
        lambda *_args, **_kwargs: pytest.fail("must not start pipeline"),
    )

    with pytest.raises(HTTPException) as error:
        server.run_agent(server.RunRequest(limit=0), user_id=1)

    assert error.value.status_code == 422


def test_run_email_is_sent_only_to_authenticated_account(monkeypatch):
    database = FakeAuthDatabase()
    database.users["person@example.com"] = (
        7,
        "unused",
        {},
        "person@example.com",
    )
    profile = {
        "name": "Person",
        "current_title": "Backend Developer",
        "core_skills": ["Python"],
        "target_titles": ["Python Developer"],
        "target_locations": [],
    }
    monkeypatch.setattr(server, "connection", database.connect)
    monkeypatch.setattr(server, "get_profile_data", lambda _user_id: profile)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASS", "test-password")
    monkeypatch.setenv("MAIL_TO", "old-recipient@example.com")
    monkeypatch.delenv("VERCEL", raising=False)
    captured = {}

    def run_process(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        return type("Result", (), {"returncode": 0, "stdout": "mailed", "stderr": ""})()

    monkeypatch.setattr(server.subprocess, "run", run_process)

    result = server.run_agent(
        server.RunRequest(mode="live", send_email=True),
        user_id=7,
    )

    assert result["ok"] is True
    assert "--send" in captured["command"]
    assert captured["env"]["MAIL_TO"] == "person@example.com"
    filters = json.loads(captured["env"]["JOBHUNT_USER_FILTERS_JSON"])
    assert filters["locations"] == []
    assert filters["exclude_titles"]


def test_public_registration_creates_hashed_account_and_session(monkeypatch):
    database = FakeAuthDatabase()
    monkeypatch.setattr(server, "connection", database.connect)
    client = TestClient(server.app)

    response = client.post(
        "/api/auth/register",
        json={"email": "Person@Example.com", "password": "a-very-long-password"},
    )

    assert response.status_code == 201
    user_id, password_hash, profile, _email = database.users["person@example.com"]
    assert user_id == 1
    assert password_hash != "a-very-long-password"
    assert server.verify_password("a-very-long-password", password_hash)
    assert profile["name"] == "person"
    assert client.get("/api/auth/status").json() == {"authenticated": True}


def test_profile_updates_preserve_imported_resume_details(monkeypatch):
    database = FakeAuthDatabase()
    monkeypatch.setattr(server, "connection", database.connect)
    client = TestClient(server.app)
    client.post(
        "/api/auth/register",
        json={"email": "person@example.com", "password": "a-very-long-password"},
    )
    imported = {
        "name": "Person",
        "current_title": "Backend Developer",
        "core_skills": ["Python"],
        "target_titles": ["Python Developer"],
        "target_locations": ["Pune"],
        "years_experience": 1.5,
        "domains": ["backend development"],
        "notable_projects": ["A private project"],
        "education": "Computer applications",
        "seniority": "junior",
    }

    response = client.put("/api/profile", json=imported)

    assert response.status_code == 200
    assert response.json()["notable_projects"] == ["A private project"]


def test_login_uses_registered_account_and_rejects_invalid_password(monkeypatch):
    database = FakeAuthDatabase()
    monkeypatch.setattr(server, "connection", database.connect)
    client = TestClient(server.app)
    credentials = {"email": "person@example.com", "password": "a-very-long-password"}

    assert client.post("/api/auth/register", json=credentials).status_code == 201
    client.post("/api/auth/logout")

    invalid = client.post(
        "/api/auth/login",
        json={"email": credentials["email"], "password": "wrong-password"},
    )
    assert invalid.status_code == 401
    assert invalid.json()["detail"] == "Invalid email or password"

    valid = client.post("/api/auth/login", json=credentials)
    assert valid.status_code == 200
    assert client.get("/api/auth/status").json() == {"authenticated": True}
