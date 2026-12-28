import os
import uuid

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from jobhunt import beta
from jobhunt.catalog import connect, eligibility, import_private, migrate, publish
from jobhunt.fetch import Job
from jobhunt.store import Store


def test_hints():
    hints = eligibility(
        "Class of 2027, Bachelor's degree, 2-4 years of experience. No sponsorship."
    )
    assert set(hints) == {"Graduation", "Experience", "Degree", "Other"}


@pytest.fixture
def db(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for isolated PostgreSQL tests")
    schema = "test_" + uuid.uuid4().hex
    monkeypatch.setenv("DATABASE_URL", url)
    with connect() as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        admin.commit()
        try:
            monkeypatch.setenv(
                "DATABASE_URL", make_conninfo(url, options=f"-csearch_path={schema}")
            )
            with connect() as connection:
                migrate(connection)
                migrate(connection)
                connection.commit()
                yield connection
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


job = Job(
    "lever:demo:123",
    "lever",
    "Demo",
    "Developer",
    "Remote",
    "https://example.com",
    "Python",
)
board = {"ats": "lever", "slug": "demo", "status": "ok"}


def test_refresh(db):
    publish(db, [job], [board])
    publish(db, [], [dict(board, status="HTTP 500"), dict(board, slug="other")])
    assert db.execute("SELECT misses FROM catalog").fetchone()["misses"] == 0
    publish(db, [], [dict(board, status="empty")])
    publish(db, [], [dict(board, status="empty")])
    assert db.execute("SELECT misses FROM catalog").fetchone()["misses"] == 2
    publish(db, [job], [board])
    assert db.execute("SELECT misses FROM catalog").fetchone()["misses"] == 0


def test_accounts(db, monkeypatch, tmp_path):
    publish(
        db,
        [
            job,
            Job(
                "lever:demo:000",
                "lever",
                "Demo",
                "Artist",
                "London",
                "https://example.org",
                "Sketch",
            ),
        ],
        [board],
    )
    db.commit()

    def client():
        return TestClient(
            beta.app, base_url=beta.origin, headers={"origin": beta.origin}
        )

    a, b, guest = client(), client(), client()
    assert guest.get("/health").status_code == 200
    assert "Developer" in guest.get("/jobs?q=python").text
    assert "Artist" not in guest.get("/jobs?q=python").text
    assert guest.get("/export").status_code == 401
    pwd = "testpassword123"
    for c, name in [(a, "alice"), (b, "bob")]:
        assert (
            c.post(
                "/auth/register", data={"username": name, "password": pwd}
            ).status_code
            == 200
        )
    result = a.post(
        "/profile",
        data={"skills": "Python", "roles": "Developer", "resume": "private cv"},
    )
    assert result.text.index("Developer") < result.text.index("Artist")
    assert (
        a.post(
            "/track",
            data={"job": job.job_id, "status": "applied", "note": "private note"},
        ).status_code
        == 200
    )
    assert a.post("/feedback", data={"message": "private feedback"}).status_code == 200
    assert a.post("/logout").status_code == 200
    assert a.get("/export").status_code == 401
    assert (
        a.post("/auth/login", data={"username": "alice", "password": pwd}).status_code
        == 200
    )

    def screen(jobs, profile, **kw):
        assert profile["resume"] == "private cv"
        jobs[0].score = 8
        jobs[0].reason = "private match"

    monkeypatch.setattr(beta, "ai", True)
    monkeypatch.setattr(beta.llm, "screen", screen)
    assert "private match" in a.post("/match", data={"job": job.job_id}).text
    data = a.get("/export").json()
    assert data["tracking"][0]["status"] == "applied"
    assert data["history"][0]["note"] == "private note"
    old = tmp_path / "old.sqlite3"
    with Store(old).db as source:
        source.execute(
            "INSERT INTO jobs(job_id,title,status) VALUES('old','Private legacy','saved')"
        )
    source.close()
    for _ in range(2):
        import_private(db, data["id"], old)
    db.commit()
    assert "Private legacy" in a.get("/jobs?view=tracking").text
    assert "private" not in b.get("/export").text.lower()
    assert "Developer" not in b.get("/jobs?view=tracking").text
    assert "private note" not in guest.get("/jobs").text
    assert b.post("/track", data={"job": "old", "status": "saved"}).status_code == 400
    assert a.post("/delete", data={"password": pwd}).status_code == 200
    assert a.get("/export").status_code == 401
    for table in ("feedback", "tracking", "history"):
        assert not db.execute(f"SELECT * FROM {table}").fetchall()


def test_form_protection(db):
    c = TestClient(beta.app, base_url=beta.origin)
    assert c.get("/").status_code == 200
    assert c.get("/signin").status_code == 200
    assert c.get("/health").status_code == 503
    assert (
        c.post("/auth/register", headers={"origin": "https://example.org"}).status_code
        == 403
    )
    response = c.post(
        "/auth/register",
        headers={"origin": beta.origin},
        data={"username": "test", "password": "short"},
    )
    assert response.status_code == 422 and "short" not in response.text


def test_student_signals():
    from jobhunt.discovery import gaps

    assert (
        eligibility("For 20 years we have built software. No experience required.")[
            "Experience"
        ]
        == "No experience required"
    )
    assert "Experience" not in eligibility("For 20 years we have built software.")
    assert "2026" in eligibility("Open to 2026 and 2027 graduates.")["Graduation"]
    found, missing = gaps(
        dict(title="JavaScript", description="NoSQL communication NodeJS Docker"),
        dict(core_skills=["Java", "SQL", "C", "Node.js"], resume="used Docker"),
    )
    assert set(found) == {"Node.js", "Docker"}
    assert set(missing) == {"JavaScript", "NoSQL"}


def test_search_recovery(db):
    import re

    from jobhunt.beta import listings

    second = Job(
        "lever:demo:999",
        "lever",
        "Demo",
        "Software Intern",
        "Remote",
        "https://example.org",
        "2026 and 2027 graduates. JavaScript, NodeJS. Freshers welcome.",
    )
    publish(db, [job, second], [board])
    db.commit()
    user = dict(id=999, profile=dict(core_skills=["Java", "C", "Go", "Node.js"]))
    assert listings(db, user, "matches", "", "", 1)[0]["relevance"] == 1
    c = TestClient(beta.app, base_url=beta.origin, headers={"origin": beta.origin})
    path = "/jobs?Mode=Remote&Type=Internship&batch=2026&days=1&Level=Entry+level"
    html = c.get(path).text
    assert "Software Intern" in html and "Developer" not in html
    assert "Software Intern" not in c.get("/jobs?batch=2028").text
    assert "Software Intern" not in c.get("/jobs?q=Java").text
    assert "Software Intern" in c.get("/jobs?q=Node.js").text
    assert c.get("/signin").headers["referrer-policy"] == "same-origin"
    assert c.get("/jobs/unknown").status_code == 404
    pwd = "testpassword123"
    c.post("/auth/register", data=dict(username="sarah", password=pwd))
    c.post("/profile", data=dict(skills="Node.js"))
    assert (
        "Missing from your profile · JavaScript" in c.get("/jobs/" + second.job_id).text
    )
    saved = c.post(
        "/track", data=dict(job=second.job_id, status="saved", back=path.split("?")[1])
    )
    assert str(saved.url) == beta.origin + path
    code = re.search(
        "<code>(.*?)</code>", c.post("/recovery-code", data={"password": pwd}).text
    )[1]
    data = dict(username="sarah", password="new-password123", code=code)
    assert c.post("/recover", data=data).status_code == 200
    assert c.get("/export").status_code == 401
    assert c.post("/recover", data=data).status_code == 400
    assert c.post("/auth/login", data=data).status_code == 200
    publish(db, [job], [board, dict(board, slug="broken", status="failed")])
    db.commit()
    assert c.get("/health").status_code == 503


def test_google_digest(db, monkeypatch):
    from types import SimpleNamespace

    from fastapi.responses import RedirectResponse
    from starlette.middleware.sessions import SessionMiddleware

    from jobhunt import alerts

    async def start(request, redirect_uri, **kwargs):
        return RedirectResponse("/google/callback", 303)

    async def finish(request):
        return dict(
            userinfo=dict(
                sub="verified-user", email="student@example.org", email_verified=True
            )
        )

    monkeypatch.setattr(beta, "google_enabled", True)
    monkeypatch.setattr(
        beta,
        "oauth",
        SimpleNamespace(
            google=SimpleNamespace(
                authorize_redirect=start, authorize_access_token=finish
            )
        ),
    )
    app = SessionMiddleware(
        beta.app, secret_key="test-only", session_cookie="fake_oidc"
    )
    c = TestClient(app, base_url=beta.origin, headers={"origin": beta.origin})
    assert c.get("/google/callback").status_code == 400
    assert c.post("/google").status_code == 200
    assert (
        c.post("/google/password", data={"password": "test-password-123"}).status_code
        == 200
    )
    assert c.post("/alerts", data={"enabled": "true"}).status_code == 200
    sent = []
    monkeypatch.setattr(
        alerts, "deliver", lambda email, rows: sent.append((email, rows[0]["id"]))
    )
    publish(db, [job], [board])
    db.commit()
    alerts.daily(db)
    alerts.daily(db)
    assert sent == [("student@example.org", job.job_id)]


def test_stale_listings(db):
    publish(db, [job], [board])
    db.execute("UPDATE catalog SET last_seen=now()-interval '4 days'")
    db.commit()
    c = TestClient(beta.app, base_url=beta.origin)
    assert c.get("/jobs/" + job.job_id).status_code == 404
    assert "Developer" not in c.get("/jobs").text
    assert c.get("/health").status_code == 503
