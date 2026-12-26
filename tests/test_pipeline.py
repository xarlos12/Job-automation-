import json
from dataclasses import replace
from threading import Barrier
from unittest.mock import Mock

import pytest
import requests

from jobhunt import fetch
from jobhunt.prefilter import prefilter
from jobhunt.store import Store


JOB = fetch.Job("lever:x:1", "lever", "X", "Backend Engineer", "Remote",
                "https://example.org/jobs?id=1", "Build APIs in Java. " * 10)
BOARD = dict(ats="lever", slug="x", name="X")


def response(code):
    reply = Mock(status_code=code, headers={})
    reply.json.return_value = [{"id": "1", "text": JOB.title, "hostedUrl": JOB.url}]
    return reply


@pytest.mark.parametrize("failure", [requests.Timeout(), response(503), response(429)])
def test_retry(monkeypatch, failure):
    session = Mock()
    session.get.side_effect = [failure, response(200)]
    wait = Mock()
    monkeypatch.setattr(fetch.time, "sleep", wait)
    assert fetch.fetch_board("lever", "x", session=session)[0].title == JOB.title
    wait.assert_called_once_with(1)


def test_parallel_order_and_health(monkeypatch, tmp_path):
    barrier = Barrier(2, timeout=3)

    def poll(ats, slug, name, session, retries):
        barrier.wait()
        return [replace(JOB, company=name)], "ok"

    monkeypatch.setattr(fetch, "_request_board", poll)
    report = tmp_path / "out/health.json"
    jobs = fetch.fetch_all([BOARD, dict(BOARD, slug="y", name="Y"), BOARD, {}],
                           workers=2, sleep=0, report=report)
    assert [j.company for j in jobs] == ["X", "Y"]
    assert [r["status"] for r in json.loads(report.read_text())] == [
        "ok", "ok", "duplicate", "invalid board"]


def test_permanent_and_empty_boards():
    session = Mock()
    session.get.return_value = response(404)
    assert fetch._request_board("lever", "x", "X", session, 2) == ([], "HTTP 404")
    assert session.get.call_count == 1
    session.get.return_value = response(200)
    session.get.return_value.json.return_value = []
    assert fetch._request_board("lever", "x", "X", session, 2) == ([], "empty")


@pytest.mark.parametrize("text,keep", [
    ("3+ years building APIs", False), ("4–6 years of professional experience", False),
    ("2-5 years backend experience", True), ("No experience necessary", True),
    ("5 years of experience preferred", True), ("Founded 8 years ago", True),
    ("Minimum 4 years of experience", False), ("Up to 4 years of experience", True),
    ("3+ years of Java experience", False), ("Experience: 3-5 years", False),
])
def test_experience(text, keep):
    assert bool(prefilter([replace(JOB, description=text)], {"max_required_years": 2})) == keep


@pytest.mark.parametrize("location,description,keep", [
    ("Remote - India", "", True), ("Remote - Global", "", True),
    ("Remote - US", "", False), ("Remote (UK)", "", False),
    ("Indianapolis", "", False), ("Remote", "Must reside in Canada.", False),
    ("Remote", "US only", False), ("Remote", "", True),
    ("Bangalore, India", "", True), ("Remote - Europe", "", False),
])
def test_location(location, description, keep):
    job = replace(JOB, location=location, description=description)
    assert bool(prefilter([job], {"locations": ["india", "remote"]})) == keep


def test_duplicates_within_and_across_runs(tmp_path):
    store = Store(tmp_path / "seen.json")
    mirror = replace(JOB, ats="ashby", job_id="ashby:x:3", url="https://other.org/jobs/3")
    tracking = replace(JOB, job_id="lever:x:4", url=JOB.url + "&utm_source=email")
    distinct = replace(JOB, job_id="lever:x:5", url="https://example.org/jobs?id=5")
    assert store.unseen([JOB, JOB, tracking, mirror, distinct]) == [JOB, distinct]
    store.record([JOB], False)
    assert Store(store.path).unseen([tracking, mirror, distinct]) == [distinct]
    del store.data[JOB.job_id]["fingerprint"]
    assert store.unseen([tracking]) == []


def test_remote_scope_in_title_and_switch():
    remote = replace(JOB, title="Backend Engineer (Remote - US)")
    assert not prefilter([remote], {"locations": ["india"]})
    assert not prefilter([replace(JOB, location="Remote India")],
                         {"locations": ["india", "remote"], "allow_remote": False})
