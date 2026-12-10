import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import server
from jobhunt.persistence import PersistenceError
from jobhunt.store import Store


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


def test_run_rejects_zero_limit_without_starting_pipeline(monkeypatch):
    monkeypatch.setattr(
        server.subprocess, "run",
        lambda *_args, **_kwargs: pytest.fail("must not start pipeline"),
    )

    with pytest.raises(HTTPException) as error:
        server.run_agent(server.RunRequest(limit=0), _auth="test-session")

    assert error.value.status_code == 422
