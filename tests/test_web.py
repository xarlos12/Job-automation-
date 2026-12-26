import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobhunt import web
from jobhunt.mock import fetch_all_mock


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("config.yaml", "companies.yaml"):
        shutil.copy(name, tmp_path)
    shutil.copy("profile.example.json", tmp_path / "profile.json")
    monkeypatch.chdir(tmp_path)
    tracker = web.cli._store(web.config())
    tracker.record(fetch_all_mock()[:1], False)
    tracker.db.close()
    with TestClient(web.app, base_url="http://localhost", headers={"X-Jobhunt": "1"}) as c:
        yield c


def test_local_only(client):
    assert client.get("/api/data", headers={"Origin": "https://example.com"}).status_code == 403
    assert client.get("/api/data", headers={"Host": "example.com"}).status_code == 400
    assert client.get("/api/data", headers={"X-Jobhunt": ""}).status_code == 403


def test_updates(client, monkeypatch):
    job = client.get("/api/data").json()["jobs"][0]
    jid = job["job_id"]
    response = client.post("/api/status", json=dict(id=jid, stage="interview", note="next Friday"))
    assert response.is_success
    assert "next Friday" in client.get("/api/export").text

    def draft(jobs, *_args, **_kwargs):
        jobs[0].draft = dict(cover_note="test draft")

    monkeypatch.setattr(web.llm, "draft", draft)
    assert client.post("/api/draft", params={"id": jid}).is_success
    info = client.get("/api/job", params={"id": jid}).json()
    assert info["history"][-1]["status"] == "interview"
    assert info["description"] and "test draft" in info["kit"]


def test_settings_and_boards(client):
    settings = client.get("/api/data").json()["settings"]
    settings["max_screen_jobs"] = 7
    assert client.post("/api/config", json=settings).is_success
    assert web.config()["max_screen_jobs"] == 7
    assert client.post("/api/run?limit=8").status_code == 400
    board = dict(ats="lever", slug="web-test", name="Test")
    assert client.post("/api/config", json=board).is_success
    assert client.post("/api/config", json=board).status_code == 400
    assert client.post("/api/config", json=dict(board, remove=True)).is_success
    assert not Path("seen.json").exists()
