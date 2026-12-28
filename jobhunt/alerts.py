"""Run after refresh. Delivery is opt-in and limited to verified addresses."""

import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

from .beta import listings, origin
from .catalog import connect


def deliver(email, rows):
    message = EmailMessage()
    message["To"] = email
    message["From"] = os.environ["SMTP_FROM"]
    message["Subject"] = "Your new Jobhunt openings"
    lines = [
        f"{r['title']} · {r['company']}\n{origin}/jobs/{quote(r['id'], safe='')}"
        for r in rows
    ]
    message.set_content(
        "\n\n".join(lines + [f"Manage or stop alerts at {origin}/profile"])
    )
    with smtplib.SMTP(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=20
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)


def daily(db):
    pending = db.execute(
        "SELECT id FROM accounts WHERE alerts AND email IS NOT NULL AND (last_digest IS NULL OR last_digest<now()-interval '23 hours')"
    ).fetchall()
    db.commit()
    failed = 0
    for item in pending:
        try:
            with db.transaction():
                user = db.execute(
                    """SELECT id,profile,email,coalesce(last_digest,now()-interval '24 hours') AS since
                    FROM accounts WHERE id=%s AND alerts AND google_id IS NOT NULL
                    AND (last_digest IS NULL OR last_digest<now()-interval '23 hours') FOR UPDATE SKIP LOCKED""",
                    (item["id"],),
                ).fetchone()
                if not user:
                    continue
                rows = listings(db, user, "matches", "", "", 1, since=user["since"])[
                    :10
                ]
                if rows:
                    deliver(user["email"], rows)
                db.execute(
                    "UPDATE accounts SET last_digest=now() WHERE id=%s", (user["id"],)
                )
        except (OSError, smtplib.SMTPException):
            failed += 1
    if failed:
        raise RuntimeError(f"{failed} digest deliveries failed")


if __name__ == "__main__" and os.getenv("SMTP_HOST"):
    if not os.getenv("PUBLIC_ORIGIN") or not os.getenv("SMTP_FROM"):
        raise RuntimeError("Configure PUBLIC_ORIGIN and SMTP_FROM")
    with connect() as db:
        daily(db)
