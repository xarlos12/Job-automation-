# Public beta

Run from the repository root with Python 3.12 and an empty PostgreSQL database owned by the service role. The beta never loads the personal .env file. Set DATABASE_URL in the process environment.

```sh
python -m pip install -r requirements.txt
python -m jobhunt.catalog migrate
python -m jobhunt.catalog refresh
uvicorn jobhunt.beta:app --no-access-log
```

Visit http://localhost:8000 using that exact hostname. The service checks the Origin header on writes. Set PUBLIC_ORIGIN to the canonical HTTPS URL in production. Render's external URL is used automatically when available. Keep the original jobhunt.web app on loopback only.

## Release

Use render.yaml in the connected repository. Review the host's plan costs before provisioning. The web service and six-hour cron share a private database. Trigger the first refresh after setup and verify /health reports a fresh, nonempty catalog. /live checks database connectivity independently so an empty catalog cannot block initial startup. Set the GitHub repository variable BETA_ORIGIN to the HTTPS origin and enable Actions failure notifications for the hourly monitor. Inspect the failed count and the latest refresh.boards JSON for partial outages. Review feedback in the private feedback table. Limit database access to operators and configure backups and retention before accepting personal data.

Each successful board snapshot increments the absence count for missing jobs. Two misses hide a job from search. Reappearing jobs reopen. A failed or malformed board cannot expire its listings. Eligibility hints come from English text patterns and can miss requirements or pick up preferences. Ranking uses normalized skill tokens, title and location substrings and an experience gap penalty. It never blocks applications.

Users sign in with usernames and passwords. Users can generate one-time recovery codes from their profiles. Password accounts have no verified email until Google is linked. Use a trusted proxy with request size and IP rate limits. AI scoring is disabled by default. To offer it, configure SCREEN_PROVIDER, SCREEN_MODEL and its provider key as service secrets, disclose provider retention terms to users, and set ENABLE_AI=1. The per-job action sends the saved profile including pasted resume text to the provider. Deletion removes live database records. Backup copies and external provider retention follow operator policies.

## Upgrade and trial

Run the migration and refresh commands above on upgrades too. Refresh populates normalized skill tokens and filter hints for previously imported jobs. Refresh only against boards approved for your public catalog. The existing personal dashboard stays separate.

- Check the homepage, open an internship, share its detail URL and follow its employer link. First seen refers to catalog discovery. Employer dates can reflect edits.
- Try a graduation year and an experience level. These filters require evidence in the listing and can exclude eligible jobs with incomplete descriptions. Pay mentioned is a text hint. Always check the actual amount and terms.
- Create a test account, save skills and resume text, and open a job to compare keywords without an AI call. Save a role and verify its stage from Tracker.
- Generate a recovery code and store it privately. Resetting with the code signs out every session. Generate a replacement after using it. Without a code or previously linked Google identity, a forgotten password cannot be recovered.
- The service hides roles unseen for 72 hours, even during a prolonged source outage. The tracker retains their history. Health returns 503 if over 20 percent of boards fail, the last refresh is over 14 hours old or no current roles remain.

## Optional Google login and daily alerts

Set PUBLIC_ORIGIN to the site's canonical URL. Register the exact callback URL ending in /google/callback with Google. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and a private random SESSION_SECRET shared by all web instances. Without these, Google sign-in stays hidden. Use a verified email account to test sign-in. Existing users should link from Profile first to avoid creating a second account. Google users can set a password within five minutes of Google sign-in for deletion and recovery.

To offer daily email, set SMTP_HOST and SMTP_FROM on both web and cron. Set PUBLIC_ORIGIN on cron to the web origin. Configure SMTP_PORT (default 587), SMTP_USER and SMTP_PASSWORD on cron for STARTTLS delivery. Keep credentials in service secrets. Only opted-in Google-verified addresses receive messages. The Render refresh command runs python -m jobhunt.alerts after collection. It skips delivery when SMTP_HOST is absent. Each digest has up to ten newly discovered openings ranked by profile, with a profile link to disable alerts. Trial with a controlled mailbox before inviting users.

## Import a personal tracker

Back up SQLite and PostgreSQL first. Register the intended account. Confirm the numeric ID displayed on its profile matches the database account before importing from a trusted machine with database access. Replace 42 with that ID.

```sh
python -m jobhunt.catalog import 42 jobhunt.sqlite3 profile.json
```

The optional profile file populates only an empty profile. Existing tracked rows take precedence. Legacy job data, including kits and original scores, stays in the private export. Unmatched jobs appear in the tracker as unavailable. The original CLI and local UI still use SQLite and do not sync subsequent edits. No personal files belong in the deployment.

## Tests

Set TEST_DATABASE_URL to a disposable PostgreSQL database with schema creation privileges. Run `python -m pytest -q`. Each integration test creates and drops its own schema.
