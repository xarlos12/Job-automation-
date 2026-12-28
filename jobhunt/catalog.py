"""Postgres catalog maintenance. Run once per scheduled refresh."""

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
import yaml
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .discovery import facets, normalize
from .fetch import fetch_all


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def migrate(db):
    db.execute("SELECT pg_advisory_xact_lock(81306)")
    db.execute(Path(__file__).with_name("schema.sql").read_text())


PATTERNS = {
    "Graduation": r"\b(?:class of|graduat(?:ion|ing|e[sd]?)|batch)[^.;\n]{0,35}?20\d\d(?:\s*(?:,|and|or|/|&|–|-)\s*20\d\d)*|\b20\d\d(?:\s*(?:,|and|or|/|&|–|-)\s*20\d\d)*\s*(?:batch|graduates?|passouts?)",
    "Experience": r"\b\d{1,2}(?:\s*(?:[-–]|to)\s*\d{1,2})?\+?\s*(?:years?|yrs?)\b(?: (?:of |in )?(?:relevant |professional |work |industry |prior )?(?:experience|[\w+-]+ experience|working|developing|building)|(?=\s*(?:required|minimum)))",
    "Degree": r"\b(?:bachelor(?:['’]?s)?|master(?:['’]?s)?|ph\.?d|[bm]\.?\s?(?:tech|sc|s|ca)|mba|associate['’]?s degree)\b",
    "Other": r"[^.\n]{0,55}\b(?:sponsorship|work authori[sz]ation|citizenship|security clearance|cgpa|gpa|currently enrolled)\b[^.\n]{0,65}",
}


def eligibility(text):
    hints = {}
    for key, pattern in PATTERNS.items():
        matches = dict.fromkeys(
            m.strip() for m in re.findall(pattern, text, re.IGNORECASE)
        )
        if matches:
            hints[key] = " · ".join(list(matches)[:5])
    if re.search(
        r"\bno (?:prior |previous )?experience (?:required|needed)", text, re.IGNORECASE
    ):
        hints["Experience"] = "No experience required"
    return hints


def listing_hints(job):
    hints = facets(job.title, job.description, job.location or "")
    hints.update(eligibility(job.title + "\n" + job.description))
    experience = hints.get("Experience", "")
    if experience.startswith("No experience"):
        hints["Level"] = "Entry level"
    elif experience:
        minimum = int(re.search(r"\d+", experience)[0])
        if minimum <= 3:
            hints["Level"] = (
                "Entry level"
                if not minimum
                else ("1 year" if minimum == 1 else "2–3 years")
            )
    return hints


def publish(db, jobs, reports):
    successful = {
        f"{r['ats']}:{r['slug']}" for r in reports if r["status"] in ("ok", "empty")
    }
    if not successful:
        raise RuntimeError("No successful boards")
    db.execute(
        "UPDATE catalog SET misses=misses+1 WHERE board=ANY(%s) AND misses<2",
        (list(successful),),
    )
    with db.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO catalog(id,board,title,company,location,url,description,posted,hints,tokens)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(id) DO UPDATE SET title=excluded.title, company=excluded.company,
            location=excluded.location,url=excluded.url,description=excluded.description,
            tokens=excluded.tokens,posted=excluded.posted,hints=excluded.hints,misses=0,last_seen=now()
        """,
            [
                (
                    j.job_id,
                    j.job_id.rsplit(":", 1)[0],
                    j.title,
                    j.company,
                    j.location,
                    j.url,
                    j.description,
                    j.posted_at,
                    Jsonb(listing_hints(j)),
                    normalize(j.title + " " + j.description),
                )
                for j in jobs
                if j.url.startswith(("https://", "http://"))
            ],
        )
    db.execute("INSERT INTO refresh(boards) VALUES(%s)", (Jsonb(reports),))


def refresh(db):
    if not db.execute("SELECT pg_try_advisory_xact_lock(81305) AS acquired").fetchone()[
        "acquired"
    ]:
        return
    db.execute("DELETE FROM limits WHERE reset_at<now()")
    db.execute("DELETE FROM refresh WHERE created<now()-interval '30 days'")
    with TemporaryDirectory() as folder:
        report = Path(folder) / "boards.json"
        jobs = fetch_all(
            yaml.safe_load(Path("companies.yaml").read_text())["companies"],
            report=report,
        )
        publish(db, jobs, json.loads(report.read_text()))


def import_private(db, uid, filename, profile=None):
    """Copy personal records only. Legacy listings stay private even if no longer live."""
    if not db.execute(
        "SELECT id FROM accounts WHERE id=%s FOR UPDATE", (uid,)
    ).fetchone():
        raise ValueError("Unknown account ID")
    if profile:
        db.execute(
            "UPDATE accounts SET profile=%s WHERE id=%s AND profile='{}'",
            (Jsonb(json.loads(Path(profile).read_text())), uid),
        )
    with closing(
        sqlite3.connect(Path(filename).resolve().as_uri() + "?mode=ro", uri=True)
    ) as old:
        old.row_factory = sqlite3.Row
        for row in old.execute("SELECT * FROM jobs LEFT JOIN details USING(job_id)"):
            db.execute(
                """INSERT INTO tracking(owner,job,status,note,score,reason,legacy)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (
                    uid,
                    row["job_id"],
                    row["status"],
                    row["notes"] or "",
                    row["score"],
                    row["reason"],
                    Jsonb(dict(row)),
                ),
            )
            for event in old.execute(
                "SELECT * FROM events WHERE job_id=?", (row["job_id"],)
            ):
                db.execute(
                    """INSERT INTO history(owner,job,status,changed,note)
                    VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (
                        uid,
                        event["job_id"],
                        event["status"],
                        event["changed_at"],
                        event["note"] or "",
                    ),
                )


if __name__ == "__main__":
    with connect() as db:
        if sys.argv[1] == "migrate":
            migrate(db)
        elif sys.argv[1] == "refresh":
            refresh(db)
        elif sys.argv[1] == "import":
            import_private(db, int(sys.argv[2]), *sys.argv[3:])
        else:
            sys.exit("Use migrate, refresh or import")
