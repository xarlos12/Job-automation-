# jobhunt

[Public multi-user beta setup, PostgreSQL import and monitoring](BETA.md)

A personal job-search agent. It reads public ATS APIs every morning, throws away
the ~99% that don't fit you, scores what's left against your resume, drafts an
application kit for the best few, and emails you a digest.

**It never submits an application.** It finds, filters, ranks and drafts. You
read the digest, edit the cover note, and press submit yourself.

```
2000 postings  →  40 candidates  →  5 in your inbox
   fetch          regex/location      LLM screen
                  /freshness gate     + draft
                  (free, no LLM)
```

> **New to Python?** Read **[SETUP.md](SETUP.md)** instead — it's a 13-step guide
> that assumes you have nothing installed. This README assumes you're comfortable
> with a terminal.

---

## Personal web app

From the repository root on Linux or WSL with Python 3.12 and Node 24 installed, run

```bash
./start-web.sh
```

Open [JobHunt](http://127.0.0.1:8000) and keep the terminal running.
Press Ctrl+C to stop. The launcher installs missing dependencies, builds
React and serves both the site and API from one FastAPI process.
Keep it on loopback. It has no password or separate user accounts.
Do not expose it through a public tunnel or reverse proxy.

The dashboard and CLI use the same local SQLite database, YAML settings,
profile and reports. Company and preference edits change the YAML files.
The dashboard shows tracked jobs, including older listings which may have
closed. Only jobs recorded after the web update have stored descriptions
and application kits. Use Discover jobs to open a posting, save it or
change its stage. Drag cards in Applications or use the stage dropdown
on a phone. CSV exports include your notes.

Validate all checks public boards without AI. Run search screens new
postings using your configured provider and optional drafts. Uploading a
resume for extraction or generating a kit also calls your provider and
may incur charges. The web app never sends email or submits applications.
Avoid starting the CLI pipeline while a web search is running.
GitHub Actions runs independently and does not share this database.

## Run it in 30 seconds, no API key

```bash
git clone <your-repo> && cd jobhunt
python -m venv .venv && .venv/Scripts/activate      # Windows
# python -m venv .venv && source .venv/bin/activate # macOS/Linux
pip install -r requirements.txt

python -m jobhunt run --mock --scorer keyword
```

`--mock` runs bundled fixtures through the **real parsers** — no network.
`--scorer keyword` swaps the LLM for a dumb token-overlap stub, so the whole
pipeline runs with no secrets configured. You should see:

```
[2/5] filtering
  prefilter: 12 -> 2 (dropped title=7 location=1 experience=2 stale=0)
[3/5] screening 2 jobs (keyword stub — DEV ONLY)
  1 scored >= 5.0
[5/5] digest
  wrote out/digest.html

funnel: 12 scanned -> 2 passed filters -> 2 new -> 1 in digest
```

Open `out/digest.html` in a browser. That's the email you'd have received.

> The keyword scorer is **dev-only**. It cannot tell a Staff role from a
> new-grad one and has no idea what the words mean. It exists to prove the
> plumbing, never to build a digest you'd act on.

---

## Set it up for real

### 1. Point it at companies you'd actually join

Edit `companies.yaml`. The slug is the last path segment of a company's public
careers board:

| Board URL | `ats` | `slug` |
|---|---|---|
| `boards.greenhouse.io/stripe` | `greenhouse` | `stripe` |
| `jobs.lever.co/netlify` | `lever` | `netlify` |
| `jobs.ashbyhq.com/ramp` | `ashby` | `ramp` |

The list includes 200 boards. Boards with India-based engineering openings
whose titles suggested early-career roles at the time of review come first.
Check the experience requirements in each posting. Slugs are case-sensitive.

Run `python -m jobhunt check-boards` to test live boards without loading a
resume, contacting an AI model, emailing or recording jobs. This and normal
live runs write per-board counts and statuses to `out/boards.json`. Empty
boards can be valid. The check exits successfully if any postings were found.

The CLI polls up to six boards concurrently, keeping the configured order
for screening. Set `fetch.workers` (1–12) and `fetch.retries` (0–4) in
`config.yaml`. Transient failures get two retries by default.

For a first live run, use
`python -m jobhunt run --limit 10` to cap AI screening at ten new jobs.
This still fetches all boards and records screened jobs in `jobhunt.sqlite3`.
Review boards that repeatedly return errors or zero postings.

**No LinkedIn or Naukri.** Neither has a public API and scraping them violates
their terms of service. The three ATS endpoints above are documented, unauthenticated,
and intended to be read.

### 2. Tune the filters

`config.yaml` holds the deterministic gate that runs **before** any LLM call.
This is the whole cost story — get it right and you spend cents a day.

```yaml
filters:
  include_titles: ['\bsde\b', 'software development engineer', ...]
  exclude_titles: ['\b(staff|principal)\b', '\b(manager)\b', ...]
  locations: [bangalore, bengaluru, india]
  allow_remote: true
  max_age_days: 30
  max_required_years: 2
score_threshold: 5.0
max_per_digest: 5
```

> The experience filter checks common numeric minimums in job descriptions.
It keeps unspecified requirements and ranges starting at two years or less.
Set `max_required_years: null` to disable it. Generic remote and global roles
pass unless a recognized restriction rules them out. Remote regions outside
your location list are skipped, including broad labels like APAC. Verify
eligibility manually when the language is ambiguous.

Duplicates are checked before screening using IDs, URLs without common
tracking parameters, and matching company, title, location and normalized
descriptions of at least 100 characters across different ATS providers.
Older history entries still work for ID and URL matching.

**`sde` does not match "Software Development Engineer".** They share no
> substring. Use `\bsde\b` for the acronym *and* list the spelled-out variants
> separately, or you'll silently miss half of Amazon-style postings. There's a
> test pinning this.

### 3. Build your profile

```bash
cp .env.example .env      # add ANTHROPIC_API_KEY
python -m jobhunt profile --resume resume.pdf
```

PDFs go over as a base64 document block (Anthropic and Gemini both read them
natively — no OCR, no text extraction library). `.txt` and `.md` also work and
are the fallback for providers that can't take documents.

This writes `profile.json`. It's gitignored — read it, fix anything the model
got wrong, and keep it out of version control.

### 4. Run it

```bash
python -m jobhunt run                    # build the digest
python -m jobhunt run --send             # ...and email it
python -m jobhunt run --limit 10         # cost guard while tuning
python -m jobhunt run --no-draft         # screen only, skip the expensive pass
```

---

## Picking providers

Screening reads hundreds of jobs and wants the cheapest decent model. Drafting
runs ~5 times and wants the best one. So they're configured separately:

```bash
LLM_PROVIDER=anthropic          # sets both stages
SCREEN_PROVIDER=groq            # ...override per stage
DRAFT_PROVIDER=anthropic
SCREEN_MODEL=claude-haiku-4-5-20251001
DRAFT_MODEL=claude-sonnet-5
```

| Provider | Value | Key | PDF resumes | Notes |
|---|---|---|---|---|
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | yes | default; uses the official SDK |
| Google Gemini | `gemini` | `GEMINI_API_KEY` | yes | generous free tier |
| Groq | `groq` | `GROQ_API_KEY` | no | very fast, free tier |
| OpenAI-compatible | `openai-compatible` | `GROQ_API_KEY` + `LLM_BASE_URL` | no | Together, OpenRouter, vLLM |
| Ollama | `ollama` | none | no | fully local, `OLLAMA_HOST` |

Everything except Anthropic goes over plain `requests`, so you can delete the
`anthropic` line from `requirements.txt` and still run the whole thing.

Adding a provider is one class in [`jobhunt/providers.py`](jobhunt/providers.py)
with a `complete()` method, plus an entry in the `PROVIDERS` dict.

---

## Tracking

The CLI imports existing `seen.json` records once into `jobhunt.sqlite3`.
The JSON file stays unchanged. Back up the SQLite file when the CLI is idle.
Old records retain their scores. New AI scores include a breakdown.
Use a real ID from `out/tracker.csv` in place of the example below.

```bash
python -m jobhunt stats
python -m jobhunt status "greenhouse:stripe:5501001" saved
python -m jobhunt applied "greenhouse:stripe:5501001"
python -m jobhunt status "greenhouse:stripe:5501001" interview --note "Technical round Friday"
python -m jobhunt history "greenhouse:stripe:5501001"
```

Available stages are screened, shortlisted, saved, applied, assessment,
interview, offer, rejected and withdrawn. Updates refresh the CSV and add
a dated history event. The CSV shows the latest nonempty note. Applied
counts include candidates advanced to assessment, interview or offer.
Only explicitly marking applied sets the application date.
Keep personal notes out of shared CSV exports.

## Scheduling

[The workflow](.github/workflows/daily.yml) runs at 06:00 IST on weekdays.
GitHub Actions caches its own SQLite database and can restore the old JSON
cache for migration. Local changes do not sync to Actions. Caches can expire.
Use a local backup for long-term history.

Repository **secrets** to set (Settings → Secrets and variables → Actions):

| Secret | What |
|---|---|
| `PROFILE_JSON` | the entire contents of your local `profile.json` |
| `ANTHROPIC_API_KEY` | (or `GEMINI_API_KEY` / `GROQ_API_KEY`) |
| `SMTP_USER` / `SMTP_PASS` | Gmail address + **App Password**, not your login |
| `MAIL_TO` | where the digest goes |

Optional repository **variables**: `LLM_PROVIDER`, `SCREEN_PROVIDER`,
`DRAFT_PROVIDER`, `SCREEN_MODEL`, `DRAFT_MODEL`.

Trigger it by hand first — Actions → *daily job digest* → *Run workflow*, with
`dry_run` ticked to build the digest artifact without emailing.

Gmail needs an [App Password](https://myaccount.google.com/apppasswords); your
normal password stops working once 2FA is on.

---

## Layout

```
jobhunt/
  fetch.py       Job dataclass, strip_html, 3 pure parsers, fetch_all
  prefilter.py   title/location/freshness gate — no LLM, no cost
  providers.py   the swappable provider interface + 5 backends
  llm.py         screen() / draft() / build_profile() / keyword stub
  digest.py      HTML email (inline CSS only — Gmail strips <style>)
  mailer.py      SMTP
  store.py       SQLite dedupe + tracker + CSV export
  mock.py        fixtures in each ATS's native JSON shape
  cli.py         argparse commands for search, tracking and board checks
config.yaml      filters, thresholds, paths
companies.yaml   boards to poll
tests/           55 tests, no network, no key
```

HTTP is kept out of the parsers on purpose. Each `parse_*(slug, company, body)`
takes already-decoded JSON and returns `list[Job]`, which is what makes `--mock`
exercise the real code path instead of a parallel implementation.

Every job gets `job_id = "{ats}:{slug}:{id}"` — globally unique, so the same
role posted on two boards is still two rows, and a re-run never duplicates.

### ATS quirks the parsers handle

- **Greenhouse** — `content` is HTML-entity-escaped HTML. Unescape *before*
  stripping tags and again after, or you ship `&amp;` into the prompt.
- **Lever** — `createdAt` is epoch **milliseconds**. The full JD is split across
  `descriptionPlain` **+** `lists[].text` **+** `lists[].content` **+**
  `additionalPlain`; concatenate all four or you lose the requirements section
  and every job looks unqualified.
- **Ashby** — skip `isListed: false`; those are unpublished drafts.

---

## Tests

```bash
python -m pytest tests -q
```

No network, no API key, no cost. The suite covers:

- each parser against fixtures in its **native** ATS shape
- the two bugs that cost me an evening each: Lever's epoch-ms timestamps
  (fixture dates are generated relative to *now*, never hardcoded, so they
  can't silently age past the freshness gate) and the `\bsde\b` regex
- prefilter rejects the planted junk: wrong seniority, wrong city, wrong
  function, a stale posting, an unlisted Ashby draft
- the LLM layer with the provider stubbed: batching splits at the configured
  size, JD truncation is applied before send, fenced/preamble/object-or-array
  JSON all parse, scores land on the right job when returned out of order, a
  failed batch warns and the run continues, and the draft kit always has every
  key the digest renders

---

## Weighted scoring and cost controls

The AI rates skills (35%), experience (25%), role (15%), projects (10%) and
location (10%) in one response per batch. Python adds freshness (5%) using
the board date, which may be an update date. It falls from 10 to 0 over
30 days. Unknown dates get 5. Adjust `score_weights` in `config.yaml` to
total 100. Results remain on a 0–10 scale. The offline keyword stub uses
its own formula.

By default, each run screens up to 40 new jobs in batches of eight and
drafts up to five kits. This limits jobs, not currency or token charges.
Use `--limit 10 --no-draft` for a smaller run. Deferred and unscored jobs
remain eligible next time. Gemini retries a rate limit once after a short
wait and pauses further calls for that stage if still limited. A screening
rate limit also skips drafting. Check your provider account for actual costs.
