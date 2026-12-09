import pytest
from fastapi import HTTPException

import server


def test_run_rejects_zero_limit_without_starting_pipeline(monkeypatch):
    monkeypatch.setattr(
        server.subprocess, "run",
        lambda *_args, **_kwargs: pytest.fail("must not start pipeline"),
    )

    with pytest.raises(HTTPException) as error:
        server.run_agent(server.RunRequest(limit=0), _auth="test-session")

    assert error.value.status_code == 422
