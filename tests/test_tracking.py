import json
from dataclasses import replace
from unittest.mock import Mock

import pytest
import yaml

from jobhunt import cli, llm, providers, scoring
from jobhunt.fetch import Job
from jobhunt.store import Store

WEIGHTS = dict(zip(scoring.FACTORS, [35, 25, 15, 10, 10, 5]))
JOB = Job("lever:x:1", "lever", "X", "Developer", "India", "https://x/jobs/1", "Java")
RATING = dict(job_id=JOB.job_id, skills=10, experience=8, role=8, projects=6, location=10)


def test_weighted_score():
    provider = Mock()
    provider.complete.return_value = json.dumps([RATING])
    j = replace(JOB)
    llm.screen([j], {"name": "private"}, provider=provider, model="m", weights=WEIGHTS)
    assert j.score == 8.55 and j.breakdown["freshness"] == 5
    assert "private" not in provider.complete.call_args.args[2]
    assert "skills 10" in j.reason
    with pytest.raises(ValueError):
        scoring.validate(dict(WEIGHTS, role=20))


def test_history_import_once(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text(json.dumps({"x":dict(applied=True, applied_on="2025", emailed=True)}))
    tracker = Store(path)
    assert tracker.stats()["applied"] == 1
    assert tracker.update("x", "interview", "Friday")
    assert tracker.update("x", "offer")
    assert not tracker.update("missing", "offer")
    reopened = Store(path)
    assert [e["status"] for e in reopened.history("x")] == ["applied","interview","offer"]
    assert reopened.data["x"]["applied_on"] == "2025"
    assert "Friday" in reopened.export_csv(tmp_path / "tracker.csv").read_text()


def test_run_cap_and_incomplete_results(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    jobs = [replace(JOB, job_id=f"lever:x:{i}", url=f"https://x/jobs/{i}") for i in range(1,4)]
    monkeypatch.setattr(cli, "_fetch", lambda cfg: jobs)
    monkeypatch.setattr(cli, "_load_profile", lambda *a, **k: {})
    provider = Mock()
    provider.complete.return_value = json.dumps([RATING, {"job_id":jobs[1].job_id,"role":15}])
    monkeypatch.setattr(cli, "resolve", lambda *a: (provider, "m"))
    cfg = {"score_weights": WEIGHTS, "max_screen_jobs":2, "database_file":"db.sqlite3"}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg))
    assert cli.main(["run","--no-draft"]) == 0
    assert jobs[2].job_id not in provider.complete.call_args.args[2]
    tracker = Store("db.sqlite3")
    assert tracker.unseen(jobs) == jobs[1:]
    assert tracker.stats()["stages"] == {"shortlisted":1}
    assert cli.main(["status",JOB.job_id,"applied","--note","online"]) == 0
    assert cli.main(["history",JOB.job_id]) == 0
    assert tracker.stats()["applied"] == 1


def test_gemini_backoff(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY","stub")
    post = Mock(return_value=Mock(status_code=429, headers={"Retry-After":"2"}))
    sleep = Mock()
    monkeypatch.setattr(providers.requests,"post",post)
    monkeypatch.setattr(providers.time,"sleep",sleep)
    p = providers.GeminiProvider()
    for _ in range(3):
        with pytest.raises(providers.LLMError):
            p._post("m",{})
    assert post.call_count == 2
    sleep.assert_called_once_with(2)
