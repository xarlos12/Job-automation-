"""Public service. Deliberately separate from the localhost configuration API."""

import hashlib
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from starlette.middleware.sessions import SessionMiddleware

from . import llm
from .catalog import connect
from .discovery import SKILLS, gaps, normalize
from .fetch import Job
from .store import STAGES

app = FastAPI(openapi_url=None)
templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))
hasher = PasswordHasher()
origin = (
    os.getenv("PUBLIC_ORIGIN")
    or os.getenv("RENDER_EXTERNAL_URL")
    or "http://localhost:8000"
).rstrip("/")
secure = origin.startswith("https://")
if not secure and not re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", origin):
    raise RuntimeError("Set PUBLIC_ORIGIN to the public HTTPS origin")
cookie = "__Host-jobhunt" if secure else "jobhunt"
google_enabled = all(
    os.getenv(k) for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "SESSION_SECRET")
)
oauth = OAuth()
if google_enabled:
    app.add_middleware(
        SessionMiddleware,
        secret_key=os.environ["SESSION_SECRET"],
        session_cookie="jobhunt_oidc",
        https_only=secure,
        max_age=600,
    )
    oauth.register(
        "google",
        client_id=os.environ["GOOGLE_CLIENT_ID"],
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email"},
    )
ai = os.environ.get("ENABLE_AI") == "1"


@app.exception_handler(RequestValidationError)
async def invalid_form(request, error):
    # FastAPI's default validation errors can echo passwords and resume text.
    return JSONResponse({"detail": "Check the fields and try again."}, 422)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def throttle(key, maximum):
    with connect() as db:
        count = db.execute(
            """INSERT INTO limits VALUES(%s,1,now()+interval '1 hour')
            ON CONFLICT(bucket) DO UPDATE SET hits=CASE WHEN limits.reset_at<now()
            THEN 1 ELSE limits.hits+1 END, reset_at=CASE WHEN limits.reset_at<now()
            THEN excluded.reset_at ELSE limits.reset_at END RETURNING hits""",
            (digest(key),),
        ).fetchone()["hits"]
    if count > maximum:
        raise HTTPException(429, "Hourly limit reached")


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method == "POST":
        if request.headers.get("origin") != origin:
            return JSONResponse({"detail": "Invalid origin"}, 403)
        size = request.headers.get("content-length", "")
        if not size.isdigit() or len(size) > 6 or int(size) > 80000:
            return JSONResponse({"detail": "Form too large"}, 413)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self' https://accounts.google.com",
        }
    )
    return response


def database():
    with connect() as db:
        yield db


def account(request: Request, db=Depends(database)):
    return db.execute(
        """SELECT id,username,profile,email,alerts,google_id IS NOT NULL AS linked FROM accounts JOIN sessions ON owner=id
        WHERE digest=%s AND expires>now()""",
        (digest(request.cookies.get(cookie, "")),),
    ).fetchone()


def member(user=Depends(account)):
    if not user:
        raise HTTPException(401, "Sign in first")
    return user


@app.get("/health")
def health(db=Depends(database)):
    row = db.execute("""SELECT created>now()-interval '14 hours' AS fresh,
        (SELECT count(*) FROM catalog WHERE misses<2 AND last_seen>now()-interval '3 days' ) AS active,
        jsonb_array_length(boards) AS total, (SELECT count(*) FROM jsonb_array_elements(boards) b
          WHERE b->>'status' NOT IN ('ok','empty')) AS failed
        FROM refresh ORDER BY created DESC LIMIT 1""").fetchone()
    return JSONResponse(
        row or {"fresh": False},
        200
        if row and row["fresh"] and row["active"] and row["failed"] * 5 <= row["total"]
        else 503,
    )


@app.get("/live")
def live(db=Depends(database)):
    db.execute("SELECT 1")
    return {"ok": True}


@app.post("/auth/{action}")
def auth(
    action: str,
    request: Request,
    username: str = Form(pattern=r"^[a-zA-Z0-9_-]{3,40}$"),
    password: str = Form(min_length=12, max_length=200),
    db=Depends(database),
):
    username = username.lower()
    throttle("auth:" + request.client.host, 30)
    if action == "register":
        row = db.execute(
            """INSERT INTO accounts(username,password) VALUES(%s,%s)
            ON CONFLICT DO NOTHING RETURNING id""",
            (username, hasher.hash(password)),
        ).fetchone()
        if not row:
            raise HTTPException(409, "Username taken")
    elif action == "login":
        row = db.execute(
            "SELECT * FROM accounts WHERE username=%s", (username,)
        ).fetchone()
        try:
            if not row or not hasher.verify(row["password"], password):
                raise HTTPException(401, "Incorrect credentials")
        except VerifyMismatchError:
            raise HTTPException(401, "Incorrect credentials")
    else:
        raise HTTPException(404)
    return start_session(
        db, row, "/profile" if action == "register" else "/jobs?view=matches"
    )


def start_session(db, row, target, token=None):
    token = token or secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<now()")
    db.execute(
        "INSERT INTO sessions(digest,owner) VALUES(%s,%s)", (digest(token), row["id"])
    )
    response = RedirectResponse(target, 303)
    response.set_cookie(
        cookie, token, secure=secure, httponly=True, samesite="lax", max_age=1209600
    )
    return response


@app.post("/logout")
def logout(request: Request, db=Depends(database)):
    db.execute(
        "DELETE FROM sessions WHERE digest=%s",
        (digest(request.cookies.get(cookie, "")),),
    )
    response = RedirectResponse("/", 303)
    response.delete_cookie(cookie, secure=secure)
    return response


@app.post("/delete")
def delete(
    password: str = Form(max_length=200), user=Depends(member), db=Depends(database)
):
    verify_current(db, user, password)
    db.execute("DELETE FROM accounts WHERE id=%s", (user["id"],))
    response = RedirectResponse("/", 303)
    response.delete_cookie(cookie, secure=secure)
    return response


@app.post("/feedback")
def feedback(
    message: str = Form(min_length=1, max_length=2000),
    user=Depends(member),
    db=Depends(database),
):
    throttle("feedback:" + str(user["id"]), 10)
    db.execute(
        "INSERT INTO feedback(owner,message) VALUES(%s,%s)", (user["id"], message)
    )
    return RedirectResponse("/profile?sent=true", 303)


@app.get("/export")
def export(user=Depends(member), db=Depends(database)):
    return {
        **user,
        **{
            table: db.execute(
                f"SELECT * FROM {table} WHERE owner=%s", (user["id"],)
            ).fetchall()
            for table in ("tracking", "history", "feedback")
        },
    }


def terms(text):
    return [v.strip() for v in text.split(",") if v.strip()][:30]


@app.post("/profile")
def save(
    skills: str = Form("", max_length=500),
    roles: str = Form("", max_length=500),
    places: str = Form("", max_length=500),
    year: str = Form("", pattern=r"^(20\d\d)?$"),
    years: str = Form("", pattern=r"^\d{0,2}$"),
    resume: str = Form("", max_length=16000),
    user=Depends(member),
    db=Depends(database),
):
    profile = dict(
        user["profile"],
        core_skills=terms(skills),
        target_titles=terms(roles),
        locations=terms(places),
        graduation=year,
        years_experience=years,
        resume=resume,
    )
    db.execute(
        "UPDATE accounts SET profile=%s WHERE id=%s", (Jsonb(profile), user["id"])
    )
    db.execute(
        "UPDATE tracking SET score=NULL,reason=NULL WHERE owner=%s", (user["id"],)
    )
    return RedirectResponse("/jobs?view=matches", 303)


@app.post("/track")
def track(
    back: str = Form("", max_length=3000),
    job: str = Form(),
    status: str = Form(),
    note: str = Form("", max_length=4000),
    user=Depends(member),
    db=Depends(database),
):
    uid = user["id"]
    if (
        status not in STAGES
        or not db.execute(
            """SELECT 1 FROM catalog WHERE id=%s
        UNION ALL SELECT 1 FROM tracking WHERE job=%s AND owner=%s""",
            (job, job, uid),
        ).fetchone()
    ):
        raise HTTPException(400, "Unknown job or stage")
    db.execute(
        """INSERT INTO tracking(owner,job,status,note) VALUES(%s,%s,%s,%s)
        ON CONFLICT(owner,job) DO UPDATE SET status=excluded.status,note=excluded.note,updated=now()""",
        (uid, job, status, note),
    )
    db.execute(
        "INSERT INTO history(owner,job,status,note) VALUES(%s,%s,%s,%s)",
        (uid, job, status, note),
    )
    return RedirectResponse("/jobs?" + back if back else "/jobs?view=tracking", 303)


@app.post("/match")
def match(job: str = Form(), user=Depends(member), db=Depends(database)):
    if not ai or not user["profile"]:
        raise HTTPException(400, "Matching requires a profile and configured provider")
    throttle("ai:" + str(user["id"]), 10)
    throttle("ai-global", 100)
    row = db.execute(
        "SELECT * FROM catalog WHERE id=%s AND misses<2 AND last_seen>now()-interval '3 days'",
        (job,),
    ).fetchone()
    if not row:
        raise HTTPException(404)
    listing = Job(
        job,
        row["board"].split(":")[0],
        row["company"],
        row["title"],
        row["location"],
        row["url"],
        row["description"],
        row["posted"],
    )
    llm.screen(
        [listing],
        user["profile"],
        weights={
            "skills": 30,
            "experience": 20,
            "role": 20,
            "projects": 15,
            "location": 10,
            "freshness": 5,
        },
        locations=user["profile"].get("locations", []),
    )
    if listing.score is None:
        raise HTTPException(502, "Unable to score this listing")
    db.execute(
        """INSERT INTO tracking(owner,job,status,score,reason) VALUES(%s,%s,'screened',%s,%s)
        ON CONFLICT(owner,job) DO UPDATE SET score=excluded.score,reason=excluded.reason,updated=now()""",
        (user["id"], job, listing.score, listing.reason),
    )
    return RedirectResponse("/jobs?view=tracking", 303)


@app.post("/forget")
def forget(job: str = Form(), user=Depends(member), db=Depends(database)):
    db.execute("DELETE FROM tracking WHERE owner=%s AND job=%s", (user["id"], job))
    return RedirectResponse("/jobs?view=tracking", 303)


def listings(db, user, view, q, location, page, filters=None, detail="", since=None):
    profile = user["profile"] if user else {}
    filters = filters or {}
    args = {
        "detail": detail,
        "since": since,
        "batch": filters.get("batch", ""),
        "days": int(filters.get("days") or 0),
        "facets": Jsonb(
            {k: filters[k] for k in ("Type", "Mode", "Level", "Pay") if filters.get(k)}
        ),
        "uid": user["id"] if user else None,
        "q": q,
        "skill_q": normalize(q)
        if normalize(q) in {normalize(s) for s in SKILLS}
        else "",
        "loc": location,
        "offset": 20 * (page - 1),
        "tracking": view == "tracking",
        "matches": view == "matches",
        "skills": sorted(
            {normalize(x) for x in profile.get("core_skills", []) if normalize(x)}
        ),
        "roles": profile.get("target_titles") or [],
        "experience": int(profile["years_experience"])
        if re.fullmatch(r"[0-9]{1,2}", str(profile.get("years_experience")))
        else None,
        "places": profile.get("locations") or [],
        "year": str(profile.get("graduation") or ""),
    }
    return db.execute(
        """
        WITH results AS (
          SELECT coalesce(c.id,t.job) AS id,coalesce(c.title,t.legacy->>'title') AS title,
            coalesce(c.company,t.legacy->>'company') AS company,
            coalesce(c.location,t.legacy->>'location') AS location,
            coalesce(c.description,t.legacy->>'description') AS description,
            c.tokens,c.last_seen,c.url,c.posted,c.hints,c.first_seen,(coalesce(c.misses,2)>=2 OR c.last_seen<=now()-interval '3 days') AS expired,
            t.status,t.note,t.score,t.reason,t.updated
          FROM catalog c FULL JOIN (SELECT * FROM tracking WHERE owner=%(uid)s) t ON c.id=t.job
          WHERE CASE WHEN %(tracking)s THEN t.job IS NOT NULL ELSE c.misses<2 AND c.last_seen>now()-interval '3 days' END
          AND (%(detail)s='' OR c.id=%(detail)s)
          AND (%(since)s::timestamptz IS NULL OR c.first_seen>%(since)s)
          AND (%(days)s=0 OR c.first_seen>=now()-%(days)s*interval '1 day')
          AND coalesce(c.hints,'{}') @> %(facets)s
          AND (%(batch)s='' OR strpos(c.hints->>'Graduation',%(batch)s)>0)
        )
        SELECT *, CASE WHEN %(matches)s THEN
          5*EXISTS(SELECT FROM unnest(%(roles)s::text[]) r WHERE strpos(lower(title),lower(r))>0)::int
          +3*EXISTS(SELECT FROM unnest(%(places)s::text[]) p WHERE strpos(lower(location),lower(p))>0)::int
          +2*(%(year)s::text<>'' AND strpos(coalesce(hints->>'Graduation',''),%(year)s)>0)::int
          -CASE WHEN substring(hints->>'Experience' from '[0-9]+')::int > %(experience)s::int
                THEN 4 ELSE 0 END
          +(SELECT count(*) FROM unnest(%(skills)s::text[]) s
              WHERE strpos(' '||tokens||' ',' '||s||' ')>0)
          END AS relevance
        FROM results WHERE (CASE WHEN %(skill_q)s<>'' AND tokens IS NOT NULL
            THEN strpos(' '||tokens||' ',' '||%(skill_q)s||' ')>0 OR lower(company)=lower(%(q)s)
            ELSE strpos(lower(concat_ws(' ',title,company,location,description,hints::text)),lower(%(q)s))>0 END) AND strpos(lower(coalesce(location,'')),lower(%(loc)s))>0
        ORDER BY relevance DESC, CASE WHEN %(tracking)s THEN updated END DESC,first_seen DESC,id
        LIMIT 21 OFFSET %(offset)s""",
        args,
    ).fetchall()


@app.get("/")
@app.get("/jobs")
@app.get("/jobs/{listing}")
@app.get("/profile")
@app.get("/signin")
def page(
    request: Request,
    listing: str = "",
    q: str = Query("", max_length=150),
    location: str = Query("", max_length=100),
    view: str = Query("all", pattern="^(all|matches|tracking)$"),
    page: int = Query(1, le=100000, ge=1),
    sent: bool = False,
    user=Depends(account),
    db=Depends(database),
):
    path = request.url.path
    if not user and (path == "/profile" or view != "all"):
        return RedirectResponse("/signin", 303)
    options = {
        "Type": ["Internship", "Full-time", "Apprenticeship"],
        "Mode": ["Remote", "Hybrid", "On-site"],
        "Level": ["Entry level", "1 year", "2–3 years"],
        "Pay": ["Pay mentioned"],
        "days": ["1", "3", "7", "14", "30"],
    }
    filters = {k: request.query_params.get(k, "") for k in [*options, "batch"]}
    if any(
        filters[k] and filters[k] not in values for k, values in options.items()
    ) or not re.fullmatch(r"(?:20[0-9]{2})?", filters["batch"]):
        raise HTTPException(400, "Invalid filter")
    if listing:
        view = "all"
        rows = listings(db, user, view, "", "", 1, detail=listing)
        if not rows:
            raise HTTPException(404, "Listing unavailable")
    elif path == "/jobs":
        rows = listings(db, user, view, q, location, page, filters)
    else:
        rows = []
    stats = {}
    if path == "/":
        stats = db.execute("""SELECT count(*) AS active,count(*) FILTER(WHERE first_seen>now()-interval '1 day') AS recent,
             count(distinct board) AS boards FROM catalog WHERE misses<2 AND last_seen>now()-interval '3 days' """).fetchone()
        if user:
            stats.update(
                db.execute(
                    """SELECT count(*) AS tracked,count(*) FILTER(WHERE status='interview') AS interviews
                FROM tracking WHERE owner=%s""",
                    (user["id"],),
                ).fetchone()
            )
    params = urlencode(
        dict(
            view=view, q=q, location=location, **{k: v for k, v in filters.items() if v}
        )
    )
    history = {}
    if user and rows:
        for event in db.execute(
            """SELECT * FROM history WHERE owner=%s AND job=ANY(%s)
                ORDER BY changed DESC""",
            (user["id"], [r["id"] for r in rows]),
        ):
            history.setdefault(event["job"], []).append(event)
    return templates.TemplateResponse(
        request,
        "beta.html",
        {
            "path": path,
            "options": options,
            "filters": filters,
            "params": params,
            "stats": stats,
            "detail": listing,
            "gaps": gaps,
            "google": google_enabled,
            "mail": bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_FROM")),
            "back": params + "&page=" + str(page) if not listing else "",
            "user": user,
            "profile": user["profile"] if user else {},
            "rows": rows[:20],
            "more": len(rows) > 20,
            "history": history,
            "stages": STAGES,
            "view": view,
            "q": q,
            "location": location,
            "page": page,
            "sent": sent,
            "ai": ai,
        },
    )


@app.post("/recovery-code")
def recovery_code(
    password: str = Form(max_length=200), user=Depends(member), db=Depends(database)
):
    verify_current(db, user, password)
    code = secrets.token_urlsafe(24)
    db.execute(
        "UPDATE accounts SET recovery=%s WHERE id=%s", (digest(code), user["id"])
    )
    return HTMLResponse(
        f"<title>Recovery code</title><p>Save this one-time recovery code in your password manager. It replaces your previous code.</p><code>{code}</code><p><a href='/profile'>Back to profile</a></p>"
    )


@app.post("/recover")
def recover(
    request: Request,
    username: str = Form(max_length=40),
    code: str = Form(max_length=100),
    password: str = Form(min_length=12, max_length=200),
    db=Depends(database),
):
    throttle("recover:" + request.client.host, 10)
    row = db.execute(
        "UPDATE accounts SET password=%s,recovery=NULL WHERE username=%s AND recovery=%s RETURNING id",
        (hasher.hash(password), username.lower(), digest(code.strip())),
    ).fetchone()
    if not row:
        raise HTTPException(400, "Invalid username or recovery code")
    db.execute("DELETE FROM sessions WHERE owner=%s", (row["id"],))
    return RedirectResponse("/signin", 303)


def verify_current(db, user, password):
    row = db.execute(
        "SELECT password FROM accounts WHERE id=%s", (user["id"],)
    ).fetchone()
    try:
        hasher.verify(row["password"], password)
    except VerifyMismatchError:
        raise HTTPException(403, "Incorrect password")


@app.post("/alerts")
def alerts(enabled: bool = Form(False), user=Depends(member), db=Depends(database)):
    if enabled and not user["email"]:
        raise HTTPException(400, "Link Google to verify your email first")
    db.execute("UPDATE accounts SET alerts=%s WHERE id=%s", (enabled, user["id"]))
    return RedirectResponse("/profile", 303)


@app.post("/google")
async def google_start(
    request: Request,
    user=Depends(account),
    password: str = Form("", max_length=200),
    db=Depends(database),
):
    if not google_enabled:
        raise HTTPException(404)
    if user:
        verify_current(db, user, password)
    request.session.clear()
    request.session["link"] = user["id"] if user else 0
    return await oauth.google.authorize_redirect(
        request, origin + "/google/callback", prompt="select_account"
    )


@app.get("/google/callback")
async def google_finish(request: Request, user=Depends(account), db=Depends(database)):
    if not google_enabled:
        raise HTTPException(404)
    link = request.session.pop("link", None)
    if link != (user["id"] if user else 0):
        raise HTTPException(400, "Restart Google sign-in")
    try:
        token = await oauth.google.authorize_access_token(request)
    except (OAuthError, ValueError):
        raise HTTPException(400, "Google sign-in failed")
    info = token.get("userinfo", {})
    if (
        info.get("email_verified") is not True
        or not info.get("sub")
        or not info.get("email")
    ):
        raise HTTPException(400, "Verified Google email required")
    sub, email = info["sub"], info["email"]
    if link:
        try:
            db.execute(
                "UPDATE accounts SET google_id=%s,email=%s WHERE id=%s AND google_id IS NULL",
                (sub, email, link),
            )
        except UniqueViolation:
            raise HTTPException(409, "Google account already linked")
        return RedirectResponse("/profile", 303)
    row = db.execute(
        """INSERT INTO accounts(username,password,google_id,email) VALUES(%s,%s,%s,%s)
        ON CONFLICT(google_id) DO UPDATE SET email=excluded.email RETURNING id""",
        (
            "student_" + secrets.token_hex(6),
            hasher.hash(secrets.token_urlsafe()),
            sub,
            email,
        ),
    ).fetchone()
    session_token = secrets.token_urlsafe(32)
    response = start_session(db, row, "/profile", session_token)
    # A recent Google login can authorize password setup or reset.
    request.session["reset"] = digest(session_token)
    request.session["until"] = time.time() + 300
    return response


@app.post("/google/password")
def set_password(
    request: Request,
    password: str = Form(min_length=12, max_length=200),
    user=Depends(member),
    db=Depends(database),
):
    current = digest(request.cookies.get(cookie, ""))
    if (
        not google_enabled
        or request.session.get("reset") != current
        or request.session.get("until", 0) < time.time()
    ):
        raise HTTPException(403, "Sign out and sign in with Google again first")
    request.session.clear()
    db.execute(
        "UPDATE accounts SET password=%s,recovery=NULL WHERE id=%s",
        (hasher.hash(password), user["id"]),
    )
    db.execute(
        "DELETE FROM sessions WHERE owner=%s AND digest<>%s", (user["id"], current)
    )
    return RedirectResponse("/profile", 303)
