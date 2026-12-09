from types import SimpleNamespace

import pytest

from jobhunt import cli
from jobhunt.fetch import Job


@pytest.mark.parametrize("send_error, expected_exit", [(None, 0), (RuntimeError("SMTP error"), 1)])
def test_run_emails_digest_when_there_are_no_new_jobs(
    monkeypatch, send_error, expected_exit
):
    class EmptyStore:
        def __init__(self, _path):
            pass

        def unseen(self, jobs):
            return []

        def stats(self):
            return {}

    sent = []

    def send_email(subject, document):
        sent.append((subject, document))
        if send_error:
            raise send_error

    monkeypatch.setattr(cli, "_cfg", lambda _path: {"filters": {}})
    monkeypatch.setattr(cli, "_load_profile", lambda *_args, **_kwargs: {"name": "Test"})
    monkeypatch.setattr(cli, "Store", EmptyStore)
    monkeypatch.setattr(cli, "fetch_all_mock", lambda: [object()])
    monkeypatch.setattr(cli, "prefilter", lambda jobs, _filters: jobs)
    monkeypatch.setattr(cli.digest_mod, "build", lambda *_args: ("subject", "digest"))
    monkeypatch.setattr(cli.digest_mod, "write", lambda *_args: "digest.html")
    monkeypatch.setattr(cli.mailer, "send", send_email)

    args = SimpleNamespace(
        config="config.yaml",
        mock=True,
        scorer="keyword",
        no_draft=False,
        send=True,
        limit=None,
    )
    result = cli.cmd_run(args)

    assert result == expected_exit
    assert sent == [("subject", "digest")]


def test_run_does_not_mark_jobs_from_failed_screen_batches_as_seen(monkeypatch):
    jobs = [
        Job(job_id=f"lever:acme:{i}", ats="lever", company="Acme",
            title=f"Backend Engineer {i}", location="Bangalore",
            url=f"https://example.com/{i}", description="Go")
        for i in range(2)
    ]

    class RecordingStore:
        def __init__(self, _path):
            self.recorded = []

        def unseen(self, _jobs):
            return jobs

        def stats(self):
            return {}

        def record(self, seen, emailed):
            self.recorded = seen

        def export_csv(self, _path):
            return "tracker.csv"

    store = RecordingStore("seen.json")
    monkeypatch.setattr(cli, "_cfg", lambda _path: {"filters": {}})
    monkeypatch.setattr(cli, "_load_profile", lambda *_args, **_kwargs: {"name": "Test"})
    monkeypatch.setattr(cli, "Store", lambda _path: store)
    monkeypatch.setattr(cli, "fetch_all_mock", lambda: jobs)
    monkeypatch.setattr(cli, "prefilter", lambda postings, _filters: postings)
    monkeypatch.setattr(
        cli, "resolve", lambda _stage: (SimpleNamespace(name="stub"), "model")
    )

    def screen(postings, *_args, **_kwargs):
        postings[0].score = 8
        postings[0].reason = "match"
        return postings

    monkeypatch.setattr(cli.llm, "screen", screen)
    monkeypatch.setattr(cli.llm, "draft", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(cli.digest_mod, "build", lambda *_args: ("subject", "digest"))
    monkeypatch.setattr(cli.digest_mod, "write", lambda *_args: "digest.html")

    args = SimpleNamespace(
        config="config.yaml", mock=True, scorer="llm", no_draft=False,
        send=False, limit=None,
    )
    assert cli.cmd_run(args) == 0
    assert [job.job_id for job in store.recorded] == [jobs[0].job_id]


def test_run_rejects_nonpositive_limit_before_fetching(monkeypatch):
    monkeypatch.setattr(cli, "fetch_all_mock", lambda: pytest.fail("must not fetch"))
    args = SimpleNamespace(
        config="config.yaml", mock=True, scorer="keyword", no_draft=False,
        send=False, limit=0,
    )

    assert cli.cmd_run(args) == 1
