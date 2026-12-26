"""Fetch jobs from public ATS APIs. No auth, no scraping, no ToS risk."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path
import json
import html
import re
import time
from dataclasses import dataclass, asdict, field
from typing import Any, Iterable

import requests

UA = {"User-Agent": "jobhunt/1.0 (personal job search agent)"}
TIMEOUT = 20

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")
_NL = re.compile(r"\n{3,}")


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<\s*(br|/p|/div|/li|/h[1-6])\s*/?>", "\n", text, flags=re.I)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    text = _WS.sub(" ", text)
    text = _NL.sub("\n\n", text)
    return text.strip()


@dataclass
class Job:
    job_id: str          # stable global id for dedupe: "<ats>:<slug>:<id>"
    ats: str
    company: str
    title: str
    location: str
    url: str
    description: str
    posted_at: str | None = None
    salary: str | None = None
    # filled in later by the pipeline
    score: float | None = None
    reason: str | None = None
    draft: dict[str, Any] = field(default_factory=dict)

    breakdown: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------
# Adapters. Each takes the raw JSON body and returns list[Job].
# Keeping parse separate from HTTP is what makes offline testing possible.
# --------------------------------------------------------------------------

def parse_greenhouse(slug: str, company: str, body: Any) -> list[Job]:
    out = []
    for j in (body or {}).get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        out.append(Job(
            job_id=f"greenhouse:{slug}:{j.get('id')}",
            ats="greenhouse",
            company=company,
            title=(j.get("title") or "").strip(),
            location=loc.strip(),
            url=j.get("absolute_url") or "",
            description=strip_html(j.get("content")),
            posted_at=j.get("updated_at") or j.get("first_published"),
        ))
    return out


def parse_lever(slug: str, company: str, body: Any) -> list[Job]:
    out = []
    for j in (body or []):
        cats = j.get("categories") or {}
        # Lever splits the JD across descriptionPlain + a `lists` array.
        chunks = [j.get("descriptionPlain") or strip_html(j.get("description"))]
        for lst in (j.get("lists") or []):
            chunks.append(str(lst.get("text") or ""))
            chunks.append(strip_html(lst.get("content")))
        chunks.append(j.get("additionalPlain") or strip_html(j.get("additional")))
        ts = j.get("createdAt")
        posted = None
        if isinstance(ts, (int, float)):
            posted = time.strftime("%Y-%m-%d", time.gmtime(ts / 1000))
        out.append(Job(
            job_id=f"lever:{slug}:{j.get('id')}",
            ats="lever",
            company=company,
            title=(j.get("text") or "").strip(),
            location=(cats.get("location") or "").strip(),
            url=j.get("hostedUrl") or j.get("applyUrl") or "",
            description="\n\n".join(c for c in chunks if c).strip(),
            posted_at=posted,
            salary=cats.get("commitment"),
        ))
    return out


def parse_ashby(slug: str, company: str, body: Any) -> list[Job]:
    out = []
    for j in (body or {}).get("jobs", []):
        if j.get("isListed") is False:
            continue
        comp = j.get("compensation") or {}
        salary = None
        summary = comp.get("compensationTierSummary") or comp.get("summaryComponents")
        if isinstance(summary, str):
            salary = summary
        out.append(Job(
            job_id=f"ashby:{slug}:{j.get('id')}",
            ats="ashby",
            company=company,
            title=(j.get("title") or "").strip(),
            location=(j.get("location") or "").strip(),
            url=j.get("jobUrl") or j.get("applyUrl") or "",
            description=(j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")) or "").strip(),
            posted_at=j.get("publishedAt"),
            salary=salary,
        ))
    return out


ENDPOINTS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", parse_greenhouse),
    "lever":      ("https://api.lever.co/v0/postings/{slug}?mode=json", parse_lever),
    "ashby":      ("https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true", parse_ashby),
}


def _request_board(ats, slug, name, session, retries):
    url, parser = ENDPOINTS[ats]
    for attempt in range(retries + 1):
        delay = 2 ** attempt
        try:
            response = session.get(url.format(slug=slug), headers=UA, timeout=TIMEOUT)
            status = response.status_code
            if status == 200:
                body = response.json()
                items = body if ats == "lever" else body.get("jobs")
                if not isinstance(items, list):
                    return [], "invalid payload"
                jobs = parser(slug, name, body)
                valid = [j for j in jobs if j.title and j.url and not j.job_id.endswith(":None")]
                if len(valid) != len(jobs):
                    return valid, "invalid postings"
                return valid, "ok" if valid else "empty"
            error = f"HTTP {status}"
            if status not in (408, 429, 500, 502, 503, 504):
                break
            wait = response.headers.get("Retry-After", "")
            if wait:
                if not wait.isdigit() or int(wait) > 30:
                    break
                delay = max(delay, int(wait))
        except (requests.Timeout, requests.ConnectionError) as exc:
            error = type(exc).__name__
        except (requests.RequestException, ValueError, TypeError, AttributeError,
                KeyError, OverflowError, OSError) as exc:
            return [], type(exc).__name__
        if attempt < retries:
            time.sleep(delay)
    return [], error


def fetch_board(ats: str, slug: str, company: str | None = None,
                session: requests.Session | None = None) -> list[Job]:
    if ats not in ENDPOINTS:
        raise ValueError(f"unknown ATS: {ats}")
    jobs, status = _request_board(ats, slug, company or slug, session or requests, 2)
    if status != "ok":
        print(f"  ! {ats}/{slug} -> {status}")
    return jobs


def fetch_all(companies: Iterable[dict], sleep: float = 0.25, *, workers=6,
              retries=2, report=None) -> list[Job]:
    """Fetch concurrently, retaining YAML order for --limit and duplicate selection."""
    boards = []
    seen = set()
    for item in companies:
        row = item if isinstance(item, dict) else {}
        ats, slug = row.get("ats"), row.get("slug")
        name = row.get("name") or slug
        status = None
        if (not isinstance(ats, str) or ats not in ENDPOINTS or
                not isinstance(slug, str) or not re.fullmatch(r"[\w.-]+", slug)
                or slug in (".", "..") or not isinstance(name, str)):
            status = "invalid board"
        elif (ats, slug) in seen:
            status = "duplicate"
        else:
            seen.add((ats, slug))
        boards.append((ats, slug, name, status))

    def poll(board):
        ats, slug, name, status = board
        if status:
            return [], status
        with requests.Session() as session:
            result = _request_board(ats, slug, name, session, max(0, min(4, retries)))
        if sleep:
            time.sleep(sleep)
        return result

    jobs, rows = [], []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 12))) as pool:
        for (ats, slug, name, _), (got, status) in zip(boards, pool.map(poll, boards)):
            print(f"  {name} ({ats}/{slug}) {len(got)} jobs [{status}]")
            rows.append(dict(ats=ats, slug=slug, name=name, status=status, jobs=len(got)))
            jobs.extend(got)
    print("  boards:", dict(Counter(r["status"] for r in rows)))
    if report:
        path = Path(report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return jobs
