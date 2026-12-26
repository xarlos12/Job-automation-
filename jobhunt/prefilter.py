"""Deterministic filter that runs BEFORE any LLM call.

This is the whole cost story: ~2000 raw jobs -> ~40 candidates for ~0 rupees,
so Claude only ever reads jobs that already passed title + location + freshness.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .fetch import Job

_REMOTE = re.compile(r"\b(?:remote|anywhere|work from home|wfh|worldwide)\b", re.I)
_YEARS = re.compile(
    r"(?P<label>experience\s*[:=-]\s*)?\b(?P<years>\d{1,2})(?:\s*(?:-|–|—|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b"
    r"(?(label)|['’]?(?:\s+of)?\s+(?:(?:relevant|professional|industry|work|software|development|"
    r"engineering|java|python|programming|technical|hands-on|prior|practical|commercial|backend|full[- ]time|related)\s+)*"
    r"(?:experience|building|developing|working|designing|programming|coding)\b)", re.I)


def exceeds_experience(description: str, limit: int) -> bool:
    for match in _YEARS.finditer(description):
        if int(match["years"]) <= limit:
            continue
        before = re.split(r"[.;\n]", description[:match.start()].lower())[-1]
        after = re.split(r"[.;\n,]", description[match.end():].lower())[0][:55]
        if re.search(r"preferred|optional|nice.to.have|bonus|up to|at most|maximum", before[-65:]):
            continue
        if re.search(r"preferred|optional|nice.to.have|a plus|not required", after):
            continue
        return True
    return False


def location_ok(job: Job, places: re.Pattern | None, allow_remote: bool) -> bool:
    loc = job.location.lower().strip()
    remote = _REMOTE.search(loc) or re.search(r"\bremote\b", job.title, re.I)
    if remote and not allow_remote:
        return False
    if not places:
        return True
    if remote:
        # Explicit residency requirements can override a generic remote label.
        restriction = re.search(
            r"\b(?:must (?:be (?:based|located)|reside|live) in|remote only in)\s+"
            r"(?:the )?([^.;\n]{1,60})", job.description, re.I)
        if restriction and not places.search(restriction[1]):
            return False
        if re.search(r"\b(?:us|usa|u\.s\.?|uk|canada|europe|eu|emea|united states)"
                     r"[ -]+only\b", job.description + " " + job.title, re.I):
            return False
        if re.search(r"\bremote\s*[-:(,]\s*(?:us|usa|uk|canada|europe|eu|emea|united states)\b",
                     job.title, re.I) and not places.search(job.title):
            return False
    if places.search(loc):
        return True
    if not remote:
        return False
    # A foreign qualifier such as "Remote - US" must not pass as generic.
    scope = re.sub(r"\b(?:remote|global|worldwide|anywhere|work from home|wfh|"
                   r"fully|100|work|from|in|the|world|international|based)\b", "", loc)
    return not re.search(r"\w", scope)


def _any_match(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def prefilter(jobs: list[Job], cfg: dict) -> list[Job]:
    inc = cfg.get("include_titles") or [r"."]
    exc = cfg.get("exclude_titles") or []
    locs = [l.lower() for l in (cfg.get("locations") or [])]
    locs = [re.escape(l.strip()) for l in locs if l.strip() and not _REMOTE.fullmatch(l.strip())]
    places = re.compile(r"\b(?:" + "|".join(locs) + r")\b", re.I) if locs else None
    limit = cfg.get("max_required_years")
    allow_remote = bool(cfg.get("allow_remote", True))
    max_age = cfg.get("max_age_days")
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age) if max_age else None

    kept, stats = [], {"title": 0, "location": 0, "age": 0, "experience": 0}
    for j in jobs:
        if not _any_match(inc, j.title) or (exc and _any_match(exc, j.title)):
            stats["title"] += 1
            continue

        if not location_ok(j, places, allow_remote):
            stats["location"] += 1
            continue
        if limit is not None and exceeds_experience(j.description or "", limit):
            stats["experience"] += 1
            continue

        if cutoff:
            posted = _parse_date(j.posted_at)
            if posted and posted < cutoff:
                stats["age"] += 1
                continue

        kept.append(j)

    print(f"  prefilter: {len(jobs)} -> {len(kept)} "
          f"(dropped title={stats['title']} location={stats['location']} experience={stats['experience']} stale={stats['age']})")
    return kept
