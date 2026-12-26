"""SQLite job history, deduplication and application tracking."""
from __future__ import annotations

import sqlite3
import csv
import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit
import json
from datetime import datetime, timezone
from pathlib import Path

from .fetch import Job


def _url_key(url):
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return None
    if not parts.netloc or not (parts.path.strip("/") or parts.query):
        return None
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in
                   {"gh_src", "lever-source", "referrer"})
    return parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), parts.fragment


def _fingerprint(job):
    # Identical titles alone can describe many different requisitions.
    fields = [" ".join((v or "").casefold().split()) for v in
              (job.company, job.title, job.location, job.description)]
    if not all(fields) or len(fields[-1]) < 100:
        return None
    return hashlib.sha256("\n".join(fields).encode()).hexdigest()


STAGES = ("screened", "shortlisted", "saved", "applied", "assessment",
          "interview", "offer", "rejected", "withdrawn")


class Store:
    def __init__(self, path="jobhunt.sqlite3", legacy=None):
        path = Path(path)
        if path.suffix == ".json":
            legacy, path = path, path.with_suffix(".sqlite3")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY, first_seen TEXT, company TEXT, title TEXT,
                location TEXT, url TEXT, score REAL, reason TEXT, fingerprint TEXT,
                emailed INTEGER, applied INTEGER, applied_on TEXT, status TEXT,
                updated_at TEXT, notes TEXT DEFAULT '', breakdown TEXT);
            CREATE TABLE IF NOT EXISTS details (
                job_id TEXT PRIMARY KEY, description TEXT, posted TEXT, kit TEXT);
            CREATE TABLE IF NOT EXISTS events (
                job_id TEXT, status TEXT, changed_at TEXT, note TEXT);
            CREATE INDEX IF NOT EXISTS events_job ON events(job_id);
        """)
        if not self.db.execute("PRAGMA user_version").fetchone()[0]:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if legacy and Path(legacy).is_file():
                    rows = json.loads(Path(legacy).read_text(encoding="utf-8"))
                    for jid, row in rows.items():
                        stage = "applied" if row.get("applied") else "screened"
                        self._insert(jid, row, stage, row.get("applied_on") or row.get("first_seen"))
                self.db.execute("PRAGMA user_version = 1")

    def _insert(self, jid, row, stage, now):
        cols = ("first_seen", "company", "title", "location", "url", "score",
                "reason", "fingerprint", "emailed", "applied", "applied_on", "breakdown")
        cur = self.db.execute(
            f"INSERT INTO jobs(job_id,{','.join(cols)},status,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(job_id) DO NOTHING",
            (jid, *(row.get(k) for k in cols), stage, now))
        if cur.rowcount:
            self.db.execute("INSERT INTO events VALUES (?,?,?,?)", (jid, stage, now, ""))

    @property
    def data(self):
        return {r["job_id"]: dict(r) for r in self.db.execute("SELECT * FROM jobs")}

    def unseen(self, jobs: list[Job]) -> list[Job]:
        rows = self.data
        ids = set(rows)
        urls = {_url_key(row.get("url")) for row in rows.values()}
        sources = {}
        for jid, row in rows.items():
            if row.get("fingerprint"):
                sources.setdefault(row["fingerprint"], set()).add(jid.split(":")[0])
        kept = []
        for job in jobs:
            url, key = _url_key(job.url), _fingerprint(job)
            if job.job_id in ids or (url and url in urls):
                continue
            if key and sources.get(key, set()) - {job.ats}:
                continue
            ids.add(job.job_id)
            urls.add(url)
            if key:
                sources.setdefault(key, set()).add(job.ats)
            kept.append(job)
        return kept

    def record(self, jobs, emailed, shortlisted=()):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.db:
            for job in jobs:
                picked = job.job_id in shortlisted
                row = dict(vars(job), first_seen=now, fingerprint=_fingerprint(job),
                           emailed=emailed and picked, applied=False,
                           breakdown=json.dumps(job.breakdown) if job.breakdown else None)
                self._insert(job.job_id, row, "shortlisted" if picked else "screened", now)

                self.db.execute("INSERT OR IGNORE INTO details VALUES (?,?,?,?)",
                                (job.job_id, job.description, job.posted_at, json.dumps(job.draft)))

    def update(self, jid, stage, note=""):
        if stage not in STAGES:
            raise ValueError(stage)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        applied = stage in ("applied", "assessment", "interview", "offer")
        with self.db:
            cur = self.db.execute("""
                UPDATE jobs SET status=?, updated_at=?,
                    notes=CASE WHEN ?='' THEN notes ELSE ? END,
                    applied=applied OR ?,
                    applied_on=CASE WHEN ?='applied' THEN COALESCE(applied_on, ?) ELSE applied_on END
                WHERE job_id=?""", (stage, now, note, note, applied, stage, now, jid))
            if not cur.rowcount:
                return False
            self.db.execute("INSERT INTO events VALUES (?,?,?,?)", (jid, stage, now, note))
        return True

    def mark_applied(self, job_id):
        return self.update(job_id, "applied")

    def history(self, jid):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM events WHERE job_id=? ORDER BY rowid", (jid,))]

    def stats(self):
        totals = self.db.execute("""SELECT count(*) tracked, total(emailed) emailed,
                                    total(applied) applied FROM jobs""").fetchone()
        return {**{k: int(totals[k]) for k in totals.keys()},
                "stages": dict(self.db.execute("SELECT status,count(*) FROM jobs GROUP BY status"))}

    def export_csv(self, path: str | Path = "out/tracker.csv") -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        cols = ["first_seen", "company", "title", "location", "score",
                "reason", "applied", "applied_on", "url", "emailed", "status",
                "updated_at", "notes", "breakdown"]
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["job_id"] + cols, extrasaction="ignore")
            w.writeheader()
            for row in self.db.execute("SELECT * FROM jobs ORDER BY first_seen DESC"):
                w.writerow(dict(row))
        return path
