import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  BriefcaseBusiness,
  Bookmark,
  Columns3,
  Building2,
  ChartNoAxesCombined,
  FileUser,
  Settings,
  Search,
  Moon,
  Sun,
  ArrowUpRight,
  ArrowRight,
  Menu,
  X,
  Plus,
  Download,
  Trash2,
  RefreshCw,
  Send,
  Check,
  ScanSearch,
  ChevronRight,
  Globe2,
  Target,
  Activity,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";

type Job = {
  job_id: string;
  title: string;
  company: string;
  location: string;
  status: string;
  score: number;
  url: string;
  first_seen: string;
  breakdown: string;
  reason: string;
  notes: string;
  applied: number;
};
const pages = [
  "Dashboard",
  "Discover jobs",
  "Saved jobs",
  "Applications",
  "Companies",
  "Analytics",
  "Resume & AI",
  "Settings",
];
const icons = [
  LayoutDashboard,
  BriefcaseBusiness,
  Bookmark,
  Columns3,
  Building2,
  ChartNoAxesCombined,
  FileUser,
  Settings,
];
const routes = [
  "home",
  "jobs",
  "saved",
  "applications",
  "companies",
  "analytics",
  "resume",
  "settings",
];
const number = (v: number) => v.toLocaleString("en-US");
const date = (v: string) =>
  v
    ? new Date(v).toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "Unknown";
const go = (i: number) => (location.hash = routes[i]);
async function api(path: string, body?: any) {
  const r = await fetch("/api/" + path, {
    headers: {
      "X-Jobhunt": "1",
      ...(body instanceof File ? {} : { "Content-Type": "application/json" }),
    },
    method: body === undefined ? "GET" : "POST",
    body: body instanceof File ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw Error(
      typeof e.detail === "string"
        ? e.detail
        : "Check your input and try again",
    );
  }
  return path === "export" ? r.blob() : r.json();
}
function App() {
  const [page, P] = useState(
      Math.max(0, routes.indexOf(location.hash.slice(1))),
    ),
    [data, D] = useState<any>(),
    [progress, R] = useState<any>({}),
    [msg, M] = useState(""),
    [menu, U] = useState(false),
    [dark, T] = useState(localStorage.theme === "dark");
  const [modal, O] = useState(""),
    [id, I] = useState(""),
    [details, H] = useState<any>({}),
    [q, Q] = useState(""),
    [stage, S] = useState(""),
    [sort, A] = useState("Match score"),
    [limit, L] = useState(25),
    [min, N] = useState(0);
  const [profile, F] = useState<any>(),
    [settings, C] = useState<any>(),
    [loading, B] = useState(false);
  async function reload() {
    const d = await api("data");
    D(d);
    F(d.profile);
    C(d.settings);
  }
  const error = (e: any) => M(e.message);
  useEffect(() => {
    reload().catch(error);
    const nav = () => {
      P(Math.max(0, routes.indexOf(location.hash.slice(1))));
      U(false);
      O("");
      Q("");
      S("");
      N(0);
      L(25);
      window.scrollTo(0, 0);
    };
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        O("");
        U(false);
      }
    };
    addEventListener("hashchange", nav);
    addEventListener("keydown", close);
    let busy = false;
    async function poll() {
      try {
        const p = await api("progress");
        R(p);
        if (busy && !p.busy) await reload();
        busy = p.busy;
      } catch (e) {
        error(e);
      }
    }
    poll();
    const timer = setInterval(poll, 2200);
    return () => {
      clearInterval(timer);
      removeEventListener("hashchange", nav);
      removeEventListener("keydown", close);
    };
  }, []);
  useEffect(() => {
    if (msg) {
      const t = setTimeout(() => M(""), 5000);
      return () => clearTimeout(t);
    }
  }, [msg]);
  useEffect(() => {
    if (modal === "job") {
      let active = true;
      H({});
      api("job?id=" + encodeURIComponent(id))
        .then((d) => active && H(d))
        .catch(error);
      return () => {
        active = false;
      };
    }
  }, [id, modal, data]);
  if (!data) return <div className="empty">{msg || "Opening workspace…"}</div>;
  const jobs: Job[] = data.jobs,
    boards = data.boards,
    saved = jobs.filter((j) => j.status === "saved"),
    active = boards.filter((b) => b.status === "ok").length;
  const matches = jobs.filter(
      (j) => j.score != null && j.score >= data.settings.score_threshold,
    ),
    current = jobs.find((j) => j.job_id === id);
  const name = String(data.profile.name || "").trim() || "My profile";
  async function save(path: string, value: any, close = true) {
    try {
      await api(path, value);
      await reload();
      if (close) O("");
      M("Changes saved");
    } catch (e) {
      error(e);
    }
  }
  async function run(check = false, form?: FormData) {
    try {
      await api(
        "run?check=" +
          check +
          "&limit=" +
          (form?.get("limit") || 1) +
          "&draft=" +
          !!form?.get("draft"),
        {},
      );
      O("");
      R({ busy: true, message: "Starting…" });
    } catch (e) {
      error(e);
    }
  }
  function status(j: Job, s: string, note = "") {
    save("status", { id: j.job_id, stage: s, note }, false);
  }
  function show(j: Job) {
    I(j.job_id);
    O("job");
  }
  function row(j: Job) {
    const liked = j.status === "saved";
    return (
      <div className="job" key={j.job_id}>
        <button className="row" onClick={() => show(j)}>
          <span className={"logo c" + (j.company.charCodeAt(0) % 6)}>
            {j.company.slice(0, 1)}
          </span>
          <span className="grow">
            <strong>{j.title}</strong>
            <small>
              {j.company} · {j.location || "Unspecified"}
            </small>
          </span>
          {page !== 0 && <small className="stage">{j.status}</small>}
          <span
            className={
              "score " + (j.score >= 8 ? "good" : j.score >= 5 ? "mid" : "")
            }
          >
            {j.score == null ? "N/A" : Math.round(j.score * 10) + "%"}
          </span>
        </button>
        {["screened", "shortlisted", "saved"].includes(j.status) ? (
          <button
            className="plain"
            aria-label={liked ? "Remove saved job" : "Save job"}
            onClick={() => status(j, liked ? "screened" : "saved")}
          >
            <Bookmark fill={liked ? "currentColor" : "none"} />
          </button>
        ) : (
          <button className="plain" onClick={() => show(j)}>
            <ChevronRight />
          </button>
        )}
      </div>
    );
  }
  const search = (
    <label className="search">
      <Search />
      <input
        placeholder={
          page === 4
            ? "Search companies"
            : "Search roles, companies or locations"
        }
        value={q}
        onChange={(e) => {
          Q(e.target.value);
          L(25);
        }}
      />
    </label>
  );
  const filtered = jobs.filter(
    (j) =>
      (page !== 2 || j.status === "saved") &&
      (!stage || j.status === stage) &&
      (!min || j.score >= min) &&
      [j.title, j.company, j.location]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  if (sort === "Newest")
    filtered.sort((a, b) => b.first_seen.localeCompare(a.first_seen));
  if (sort === "Company")
    filtered.sort((a, b) => a.company.localeCompare(b.company));
  const totals = [
    jobs.length,
    saved.length,
    jobs.filter((j) => j.applied).length,
    jobs.filter((j) => j.status === "interview").length,
  ];
  const stages = data.stages;
  const stats = (
    <div className="stats">
      {["Tracked jobs", "Saved jobs", "Applied", "Interviews"].map((s, i) => {
        const Icon = [BriefcaseBusiness, Bookmark, Send, Target][i];
        return (
          <button
            key={s}
            className="panel stat"
            onClick={() => go([1, 2, 3, 3][i])}
          >
            <span className={"tile t" + i}>
              <Icon />
            </span>
            <span>
              <small>{s}</small>
              <b>{number(totals[i])}</b>
            </span>
          </button>
        );
      })}
    </div>
  );
  const distribution = [
    jobs.filter((j) => j.score >= 8).length,
    jobs.filter((j) => j.score >= 5 && j.score < 8).length,
    jobs.filter((j) => j.score != null && j.score < 5).length,
    jobs.filter((j) => j.score == null).length,
  ];
  const colors = ["#087a63", "#54bba6", "#f4b55e", "var(--line)"];
  let angle = 0;
  const ring = (
    <section className="panel">
      <h2>Match breakdown</h2>
      <div
        className="ring"
        style={{
          background:
            "conic-gradient(" +
            distribution
              .map(
                (v, i) =>
                  colors[i] +
                  " " +
                  angle +
                  "% " +
                  (angle += (100 * v) / (jobs.length || 1)) +
                  "%",
              )
              .join(",") +
            ")",
        }}
      >
        <div>
          <b>{jobs.length - distribution[3]}</b>
          <small>Scored jobs</small>
        </div>
      </div>
      {distribution.map((v, i) => (
        <div key={i} className="legend">
          <i style={{ background: colors[i] }} />
          {
            [
              "Strong · 80–100%",
              "Fair · 50–79%",
              "Low · Under 50%",
              "Unscored",
            ][i]
          }
          <strong>{v}</strong>
        </div>
      ))}
    </section>
  );
  const boardList = boards.filter(
    (b) =>
      (!stage || b.status === stage) &&
      (b.name + " " + b.slug + " " + b.ats)
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  const kit = JSON.parse(details.kit || "null");
  return (
    <div className={dark ? "app dark" : "app"}>
      {menu && <div className="veil" onClick={() => U(false)} />}
      <aside className={menu ? "on" : ""}>
        <div className="brand">
          <span>
            <Send />
          </span>
          JobHunt<span className="ai">AI</span>
        </div>
        {pages.map((s, i) => {
          const Icon = icons[i];
          return (
            <React.Fragment key={s}>
              {[0, 4, 6].includes(i) && (
                <h5>
                  {i === 0 ? "Workspace" : i === 4 ? "Insights" : "Personal"}
                </h5>
              )}
              <a
                className={i === page ? "selected" : ""}
                href={"#" + routes[i]}
                onClick={() => U(false)}
              >
                <Icon />
                {s}
                {i === 2 && <em>{saved.length}</em>}
              </a>
            </React.Fragment>
          );
        })}
        <footer>
          <div className="online">
            <i /> Local workspace
          </div>
          <a href="#resume">
            <span className="avatar">{name[0]}</span>
            <span className="grow">
              {name}
              <small>Personal account</small>
            </span>
          </a>
        </footer>
      </aside>
      <main>
        <header>
          <button className="plain mobile" onClick={() => U(true)}>
            <Menu />
          </button>
          <strong>{pages[page]}</strong>
          <div className="spacer" />
          <button
            className="plain"
            aria-label="Toggle theme"
            onClick={() => {
              localStorage.theme = dark ? "light" : "dark";
              T(!dark);
            }}
          >
            {dark ? <Sun /> : <Moon />}
          </button>
          <button
            className="primary"
            disabled={progress.busy}
            onClick={() => O("run")}
          >
            <ScanSearch />
            {progress.busy ? "Running…" : "Run search"}
          </button>
        </header>
        <article>
          {progress.message && (
            <div className="notice">
              <Activity />
              {progress.message}
            </div>
          )}
          {page === 0 && (
            <>
              <div className="hero">
                <div>
                  <small>
                    <span className="dot" />{" "}
                    {new Date().toLocaleDateString("en-US", {
                      weekday: "long",
                      month: "long",
                      day: "numeric",
                    })}
                  </small>
                  <h1>Welcome back, {name.split(" ")[0]}.</h1>
                  <p>
                    {matches.length} tracked jobs meet your{" "}
                    {data.settings.score_threshold * 10}% match threshold.
                  </p>
                </div>
                <svg viewBox="0 0 390 172" className="art" aria-hidden="true">
                  {Array.from({ length: 17 }, (_, i) => (
                    <path
                      key={i}
                      d={
                        "M " +
                        (40 + i * 10) +
                        " 200 Q 125 " +
                        (60 - i * 5) +
                        " 255 " +
                        (120 - i * 5) +
                        " T 440 " +
                        (40 - i * 10)
                      }
                      fill="none"
                      stroke="#69bfaa"
                      opacity=".42"
                    />
                  ))}
                  <path
                    d="M15 129 C98 50 141 164 110 145 S168 80 240 85"
                    fill="none"
                    stroke="#138975"
                    strokeWidth="2"
                    strokeDasharray="5 6"
                  />
                  <g transform="rotate(-12 260 80)">
                    <path d="M175 52 L349 27 235 98Z" fill="#11947a" />
                    <path d="M235 98L349 27 246 140Z" fill="#064c45" />
                    <path d="M246 140L258 93 349 27Z" fill="#57bda3" />
                    <path d="M258 93L349 27 304 146Z" fill="#0a7967" />
                  </g>
                </svg>
              </div>
              {stats}
              <div className="grid">
                <section className="panel">
                  <h2>
                    Top matches
                    <button className="link" onClick={() => go(1)}>
                      View all <ArrowRight />
                    </button>
                  </h2>
                  {jobs
                    .filter((j) => j.score != null)
                    .slice(0, 7)
                    .map(row)}
                  {!jobs.length && (
                    <p>Run a search to find your first match.</p>
                  )}
                </section>
                <div className="stack">
                  {ring}
                  <section className="panel">
                    <h2>
                      Board health
                      <Globe2 />
                    </h2>
                    <b>
                      {active} / {boards.length}
                    </b>
                    <p>Active company boards at last check</p>
                    <button className="link" onClick={() => go(4)}>
                      Manage companies <ArrowRight />
                    </button>
                  </section>
                </div>
              </div>
            </>
          )}
          {[1, 2].includes(page) && (
            <>
              <div className="tools">
                {search}
                {page === 1 && (
                  <select
                    aria-label="Stage"
                    value={stage}
                    onChange={(e) => S(e.target.value)}
                  >
                    <option value="">All stages</option>
                    {stages.map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                )}
                <select
                  aria-label="Minimum match"
                  value={min}
                  onChange={(e) => N(+e.target.value)}
                >
                  {[0, 5, 7, 8, 9].map((n) => (
                    <option key={n} value={n}>
                      {n ? n * 10 + "% or higher" : "All scores"}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Sort"
                  value={sort}
                  onChange={(e) => A(e.target.value)}
                >
                  {["Match score", "Newest", "Company"].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </div>
              <section className="panel">
                <h2>{filtered.length} jobs</h2>
                {filtered.slice(0, limit).map(row)}
                {!filtered.length && (
                  <p>
                    {page === 2
                      ? "Bookmark a job in Discover jobs to see it here."
                      : "No jobs match these filters."}
                  </p>
                )}
                {filtered.length > limit && (
                  <button onClick={() => L(limit + 25)}>Load more</button>
                )}
              </section>
            </>
          )}
          {page === 3 && (
            <>
              <div className="tools">
                <p>Drag a card or open it to update its stage.</p>
                <button
                  onClick={async () => {
                    const a = document.createElement("a");
                    a.href = URL.createObjectURL(await api("export"));
                    a.download = "tracker.csv";
                    a.click();
                  }}
                >
                  <Download /> Export CSV
                </button>
              </div>
              <div className="kanban">
                {stages.slice(1).map((s) => {
                  const list = jobs.filter((j) => j.status === s);
                  return (
                    <section
                      key={s}
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        const j = jobs.find(
                          (j) => j.job_id === e.dataTransfer.getData("text"),
                        );
                        if (j) status(j, s);
                      }}
                    >
                      <h2>
                        {s} <em>{list.length}</em>
                      </h2>
                      {list.map((j) => (
                        <button
                          key={j.job_id}
                          draggable
                          onDragStart={(e) =>
                            e.dataTransfer.setData("text", j.job_id)
                          }
                          onClick={() => show(j)}
                        >
                          <strong>{j.title}</strong>
                          <small>{j.company}</small>
                          {j.notes}
                        </button>
                      ))}
                      {!list.length && <small>Drop a job here</small>}
                    </section>
                  );
                })}
              </div>
              <button onClick={() => go(1)}>
                Browse screened jobs <ArrowRight />
              </button>
            </>
          )}
          {page === 4 && (
            <>
              <div className="tools">
                {search}
                <select
                  aria-label="Board status"
                  value={stage}
                  onChange={(e) => S(e.target.value)}
                >
                  <option value="">All statuses</option>
                  {Array.from(new Set<string>(boards.map((b) => b.status))).map(
                    (s) => (
                      <option key={s}>{s}</option>
                    ),
                  )}
                </select>
                <button disabled={progress.busy} onClick={() => run(true)}>
                  <RefreshCw />
                  Validate all
                </button>
                <button onClick={() => O("board")}>
                  <Plus />
                  Add company
                </button>
              </div>
              <section className="panel">
                <h2>
                  {boardList.length} boards ·{" "}
                  {number(boardList.reduce((n, b) => n + (b.jobs || 0), 0))}{" "}
                  postings
                </h2>
                {boardList.map((b) => (
                  <div key={b.ats + b.slug} className="job">
                    <span className="grow">
                      <strong>{b.name}</strong>
                      <small>
                        {b.ats} / {b.slug}
                      </small>
                    </span>
                    {b.jobs ?? "—"}
                    <span className="score">{b.status}</span>
                    <button
                      aria-label={"Remove " + b.name}
                      className="plain"
                      onClick={() =>
                        confirm("Remove " + b.name + " from companies.yaml?") &&
                        save("config", { ...b, remove: true })
                      }
                    >
                      <Trash2 />
                    </button>
                  </div>
                ))}
              </section>
            </>
          )}
          {page === 5 && (
            <>
              {stats}
              <div className="grid">
                <section className="panel">
                  <h2>Current stages</h2>
                  {stages.map((s) => {
                    const n = jobs.filter((j) => j.status === s).length;
                    return (
                      <div key={s}>
                        <div className="legend">
                          {s}
                          <strong>{n}</strong>
                        </div>
                        <progress value={n} max={jobs.length || 1} />
                      </div>
                    );
                  })}
                </section>
                {ring}
              </div>
              <section className="panel">
                <h2>Jobs tracked by date</h2>
                {Array.from(new Set(jobs.map((j) => j.first_seen.slice(0, 10))))
                  .sort()
                  .reverse()
                  .map((d) => (
                    <div className="legend" key={d}>
                      {date(d)}
                      <strong>
                        {jobs.filter((j) => j.first_seen.startsWith(d)).length}
                      </strong>
                    </div>
                  ))}
              </section>
            </>
          )}
          {page === 6 && (
            <section className="panel form">
              <h2>Candidate profile</h2>
              <p>
                Importing sends the resume to your configured draft provider.
                Review the extracted profile before saving.
              </p>
              <label>
                {loading
                  ? "Extracting…"
                  : "Import resume · PDF, TXT or Markdown"}
                <input
                  type="file"
                  accept=".pdf,.txt,.md"
                  disabled={loading}
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    B(true);
                    try {
                      F(
                        await api(
                          "extract?pdf=" +
                            file.name.toLowerCase().endsWith(".pdf"),
                          file,
                        ),
                      );
                    } catch (e) {
                      error(e);
                    } finally {
                      B(false);
                    }
                  }}
                />
              </label>
              {["name", "current_title", "core_skills", "target_titles"].map(
                (k) => (
                  <label key={k}>
                    {k.replaceAll("_", " ")}
                    {Array.isArray(profile[k]) ? (
                      <textarea
                        value={profile[k].join(",")}
                        onChange={(e) =>
                          F({ ...profile, [k]: e.target.value.split(",") })
                        }
                      />
                    ) : (
                      <input
                        value={profile[k] || ""}
                        onChange={(e) => F({ ...profile, [k]: e.target.value })}
                      />
                    )}
                  </label>
                ),
              )}
              <details>
                <summary>Review full profile</summary>
                <pre>{JSON.stringify(profile, null, 2)}</pre>
              </details>
              <button
                className="primary"
                disabled={loading}
                onClick={() =>
                  save("profile", {
                    ...profile,
                    ...Object.fromEntries(
                      ["core_skills", "target_titles"].map((k) => [
                        k,
                        String(profile[k] || "")
                          .split(",")
                          .map((v) => v.trim())
                          .filter(Boolean),
                      ]),
                    ),
                  })
                }
              >
                Save profile
              </button>
            </section>
          )}
          {page === 7 && (
            <section className="panel form">
              <h2>Search preferences</h2>
              <label>
                Locations
                <input
                  value={settings.locations.join(",")}
                  onChange={(e) =>
                    C({ ...settings, locations: e.target.value.split(",") })
                  }
                />
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={settings.allow_remote}
                  onChange={(e) =>
                    C({ ...settings, allow_remote: e.target.checked })
                  }
                />{" "}
                Include remote roles
              </label>
              {[
                "max_required_years",
                "max_age_days",
                "score_threshold",
                "max_screen_jobs",
                "max_per_digest",
              ].map((k) => (
                <label key={k}>
                  {k.replaceAll("_", " ")}
                  <input
                    type="number"
                    value={settings[k]}
                    onChange={(e) => C({ ...settings, [k]: +e.target.value })}
                  />
                </label>
              ))}
              <h2>
                Score weights ·{" "}
                {Object.values<number>(settings.score_weights).reduce(
                  (a, b) => a + b,
                  0,
                )}
                %
              </h2>
              {Object.keys(settings.score_weights).map((k) => (
                <label key={k}>
                  {k} (%)
                  <input
                    type="number"
                    value={settings.score_weights[k]}
                    onChange={(e) =>
                      C({
                        ...settings,
                        score_weights: {
                          ...settings.score_weights,
                          [k]: +e.target.value,
                        },
                      })
                    }
                  />
                </label>
              ))}
              <button
                className="primary"
                onClick={() =>
                  save("config", {
                    ...settings,
                    locations: settings.locations.map((v) => v.trim()),
                  })
                }
              >
                Save settings
              </button>
            </section>
          )}
        </article>
      </main>
      {modal && (
        <div
          className="veil"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) O("");
          }}
        >
          <section
            className="panel dialog form"
            role="dialog"
            aria-modal="true"
          >
            <button
              aria-label="Close"
              className="plain close"
              onClick={() => O("")}
            >
              <X />
            </button>
            {modal === "run" && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  run(false, new FormData(e.currentTarget));
                }}
              >
                <h2>Run job search</h2>
                <p>
                  Fetch all {boards.length} boards and screen new jobs with{" "}
                  {data.provider}. This sends profile data to the configured
                  provider and may use paid credits. No email will be sent.
                </p>
                <label>
                  Screening limit
                  <input
                    type="number"
                    name="limit"
                    defaultValue={Math.min(10, data.settings.max_screen_jobs)}
                    min="1"
                    max={data.settings.max_screen_jobs}
                    required
                  />
                </label>
                <label>
                  <input type="checkbox" name="draft" /> Generate application
                  kits for top matches
                </label>
                <button className="primary">Start search</button>
              </form>
            )}
            {modal === "board" && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  save(
                    "config",
                    Object.fromEntries(new FormData(e.currentTarget)),
                  );
                }}
              >
                <h2>Add company</h2>
                <label>
                  Company name
                  <input name="name" required />
                </label>
                <label>
                  Provider
                  <select name="ats">
                    <option>greenhouse</option>
                    <option>ashby</option>
                    <option>lever</option>
                  </select>
                </label>
                <label>
                  Board slug
                  <input name="slug" required />
                </label>
                <button className="primary">Add board</button>
              </form>
            )}
            {modal === "job" && current && (
              <>
                <h2>{current.title}</h2>
                <p>
                  {current.company} · {current.location}
                </p>
                {/^https?:\/\//.test(current.url) && (
                  <a
                    className="primary"
                    target="_blank"
                    rel="noreferrer"
                    href={current.url}
                  >
                    Open posting <ArrowUpRight />
                  </a>
                )}
                <h3>
                  {current.score == null
                    ? "Unscored"
                    : Math.round(current.score * 10) + "% match"}
                </h3>
                <p>{current.reason}</p>
                {Object.entries<number>(
                  JSON.parse(current.breakdown || "{}"),
                ).map(([k, v]) => (
                  <div className="legend" key={k}>
                    {k}
                    <strong>{v}/10</strong>
                  </div>
                ))}
                <form
                  key={current.status + details.history?.length}
                  onSubmit={(e) => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    status(
                      current,
                      String(f.get("stage")),
                      String(f.get("note")),
                    );
                    e.currentTarget.reset();
                  }}
                >
                  <label>
                    Application stage
                    <select name="stage" defaultValue={current.status}>
                      {stages.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  </label>
                  <textarea
                    name="note"
                    placeholder="Add a note to the timeline"
                  />
                  <button className="primary">
                    <Check />
                    Save update
                  </button>
                </form>
                <h3>Timeline</h3>
                {details.history?.map((e, i) => (
                  <p key={i}>
                    {date(e.changed_at)} · {e.status} {e.note}
                  </p>
                ))}
                {details.description && (!kit || !kit.cover_note) && (
                  <button
                    disabled={loading}
                    onClick={async () => {
                      if (
                        !confirm(
                          "Send your profile and job description to your draft provider? This may use paid credits.",
                        )
                      )
                        return;
                      B(true);
                      try {
                        await api("draft?id=" + encodeURIComponent(id), {});
                        await reload();
                      } catch (e) {
                        error(e);
                      } finally {
                        B(false);
                      }
                    }}
                  >
                    {loading ? "Drafting…" : "Generate application kit"}
                  </button>
                )}
                {kit &&
                  Object.entries(kit).map(([k, v]) => (
                    <div key={k}>
                      <h3>{k.replaceAll("_", " ")}</h3>
                      <pre>{Array.isArray(v) ? v.join("\n") : String(v)}</pre>
                    </div>
                  ))}
                <h3>Job description</h3>
                <pre>
                  {details.description ||
                    "No description stored. Check the original posting for details."}
                </pre>
              </>
            )}
          </section>
        </div>
      )}
      {msg && (
        <div className="toast" role="status">
          {msg}
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
