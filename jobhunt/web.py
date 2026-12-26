"""Single-user, loopback-only UI. Run from the project root."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from ruamel.yaml import YAML

from . import cli, llm, scoring
from .store import STAGES

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
lock = threading.Lock()
progress = {"busy": False, "message": ""}
cli._load_env()


@app.middleware("http")
async def local(request: Request, call_next):
    host = request.headers.get("host")
    if request.url.path.startswith("/api/") and (
        request.headers.get("x-jobhunt") != "1"
        or request.headers.get("origin") not in (None, f"http://{host}")
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        return JSONResponse({"detail": "Local browser only"}, 403)
    response = await call_next(request)
    response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                             "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'"})
    return response


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


def config():
    return cli._cfg("config.yaml")


def read(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write(path, text):
    with tempfile.NamedTemporaryFile(mode="w", dir=Path(path).parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


KEYS = ("max_screen_jobs", "score_threshold", "max_per_digest", "score_weights")
FILTERS = ("max_required_years", "max_age_days", "allow_remote", "locations")


@app.get("/api/data")
def data():
    cfg = config()
    with closing(cli._store(cfg).db) as db:
        jobs = [dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY score DESC,first_seen DESC")]
    companies = cli._cfg(cfg["companies_file"])["companies"]
    health = {(b["ats"], b["slug"]): b for b in read(cfg["fetch"]["report"], [])}
    for b in companies:
        h = health.get((b["ats"], b["slug"]), {})
        b.update(status=h.get("status", "unchecked"), jobs=h.get("jobs"))
    return dict(jobs=jobs, boards=companies, stages=STAGES, profile=read(cfg["profile_file"], {}),
                settings={**{k: cfg[k] for k in KEYS}, **{k: cfg["filters"][k] for k in FILTERS}},
                provider=os.getenv("SCREEN_PROVIDER") or os.getenv("LLM_PROVIDER", "anthropic"))


@app.get("/api/job")
def detail(id: str):
    tracker = cli._store(config())
    with closing(tracker.db) as db:
        row = db.execute("SELECT * FROM details WHERE job_id=?", (id,)).fetchone()
        return dict(history=tracker.history(id), **(dict(row) if row else {}))


@app.post("/api/draft")
def draft(id: str):
    from .fetch import Job
    cfg = config()
    with closing(cli._store(cfg).db) as db:
        row = db.execute("""SELECT * FROM jobs JOIN details USING(job_id)
                            WHERE job_id=?""", (id,)).fetchone()
        if not row or not row["description"]:
            raise HTTPException(404, "No stored description")
        job = Job(id, id.split(":")[0], row["company"], row["title"], row["location"],
                  row["url"], row["description"])
        candidate = read(cfg["profile_file"], {})
        if not candidate:
            raise HTTPException(400, "Import your resume first")
        try:
            llm.draft([job], candidate, jd_chars=cfg["draft_jd_chars"])
        except Exception:
            raise HTTPException(502, "Check your AI provider settings")
        if not job.draft or not any(job.draft.values()):
            raise HTTPException(502, "Draft unavailable. Try again later.")
        with db:
            db.execute("UPDATE details SET kit=? WHERE job_id=?", (json.dumps(job.draft), id))
    return True


class Update(BaseModel):
    id: str
    stage: str
    note: str = Field("", max_length=3000)


@app.post("/api/status")
def status(change: Update):
    cfg = config()
    tracker = cli._store(cfg)
    with closing(tracker.db):
        if change.stage not in STAGES or not tracker.update(change.id, change.stage, change.note):
            raise HTTPException(400, "Unknown job or stage")
        tracker.export_csv(cfg["tracker_csv"])
    return True


@app.get("/api/export")
def export():
    cfg = config()
    tracker = cli._store(cfg)
    with closing(tracker.db):
        return FileResponse(tracker.export_csv(cfg["tracker_csv"]), filename="tracker.csv")


class Settings(BaseModel):
    max_screen_jobs: int = Field(ge=1, le=500)
    max_per_digest: int = Field(ge=1, le=30)
    score_threshold: float = Field(ge=0, le=10)
    score_weights: dict[str, float]
    max_required_years: int = Field(ge=0, le=60)
    max_age_days: int = Field(ge=1, le=365)
    locations: list[str] = Field(min_length=1)
    allow_remote: bool


class Board(BaseModel):
    ats: str = Field(pattern="^(greenhouse|ashby|lever)$")
    slug: str = Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,100}$")
    name: str = Field(min_length=1, max_length=120)
    remove: bool = False


@app.post("/api/config")
def save(payload: Settings | Board):
    from io import StringIO
    with lock:
        if progress["busy"]:
            raise HTTPException(409, "Wait for the search to finish")
        yaml = YAML()
        yaml.width = 200
        yaml.preserve_quotes = True
        yaml.indent(mapping=2, sequence=4, offset=2)
        path = Path("config.yaml" if isinstance(payload, Settings) else config()["companies_file"])
        doc = yaml.load(path)
        if isinstance(payload, Settings):
            try:
                scoring.validate(payload.score_weights)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            if not all(x.strip() for x in payload.locations):
                raise HTTPException(400, "Enter a location")
            for key, value in payload.model_dump().items():
                section = doc if key in KEYS else doc["filters"]
                if section[key] == value:
                    continue
                if key == "score_weights":
                    section[key].update(value)
                else:
                    section[key] = value
        else:
            rows = doc["companies"]
            found = next((r for r in rows if (r["ats"], r["slug"]) == (payload.ats, payload.slug)), None)
            if payload.remove and found and len(rows) > 1:
                rows.remove(found)
            elif not payload.remove and not found:
                rows.append(payload.model_dump(exclude={"remove"}))
            else:
                raise HTTPException(400, "Duplicate board or invalid removal")
        buf = StringIO()
        yaml.dump(doc, buf)
        write(path, buf.getvalue())
    return True


@app.post("/api/profile")
def profile(value: dict):
    if not all(isinstance(value.get(k), list) and all(isinstance(x, str) for x in value[k])
               for k in ("core_skills", "target_titles")):
        raise HTTPException(400, "Skills and titles must be lists")
    write(config()["profile_file"], json.dumps(value, indent=2))
    return True


@app.post("/api/extract")
async def extract(request: Request, pdf: bool):
    from starlette.concurrency import run_in_threadpool
    content = await request.body()
    if not content or len(content) > 5000000:
        raise HTTPException(400, "Choose a resume up to 5 MB")
    try:
        return await run_in_threadpool(llm.build_profile, resume_bytes=content if pdf else None,
                                       resume_text=None if pdf else content.decode(), is_pdf=pdf)
    except Exception:
        raise HTTPException(400, "Extraction failed. Check file format and draft provider.")


def worker(command):
    message = "Run failed. Check provider credentials or board availability."
    try:
        with subprocess.Popen([sys.executable, "-u", "-m", "jobhunt", *command],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
            count = 0
            for line in proc.stdout:
                line = line.strip()
                if re.match(r"^\[\d/5\]|^screened \d", line):
                    progress["message"] = line
                elif " jobs [" in line:
                    count += 1
                    progress["message"] = f"Checked {count} boards"
                elif line.startswith(("funnel:", "nothing new", "boards:")):
                    message = line
            if proc.wait():
                message = "Run failed. Check the board report, AI quota and credentials."
    finally:
        progress.update(busy=False, message=message)


@app.get("/api/progress")
def poll():
    return progress.copy()


@app.post("/api/run")
def run(check: bool = False, draft: bool = False, limit: int = 10):
    if not check and not 1 <= limit <= config()["max_screen_jobs"]:
        raise HTTPException(400, "Choose a limit within your settings")
    with lock:
        if progress["busy"]:
            raise HTTPException(409, "Already running")
        command = ["check-boards"] if check else ["run", "--limit", str(limit)]
        if not draft and not check:
            command.append("--no-draft")
        progress.update(busy=True, message="Starting…")
        threading.Thread(target=worker, args=(command,), daemon=True).start()
    return True


app.mount("/", StaticFiles(directory="frontend/dist", html=True, check_dir=False))
