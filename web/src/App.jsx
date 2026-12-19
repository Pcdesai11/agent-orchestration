import { useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const NAV = [
  { id: "command", label: "Command", title: "Give the desk a job.", lede: "The supervisor routes each request through research, analysis, writing, and review. Anything that leaves the desk waits for a person." },
  { id: "runs", label: "Runs", title: "Recent runs", lede: "Open a request to read the agent trace and the final answer." },
  { id: "memory", label: "Memory", title: "Memory", lede: "Search what the desk kept, then read the records written after each run." },
  { id: "escalations", label: "Escalations", title: "Escalations", lede: "Risky requests pause here until a person approves, revises, or rejects them." },
];

const SCENARIOS = [
  {
    label: "Launch brief",
    text: "Draft a launch brief for the Northline campus pilot.",
  },
  {
    label: "Recall prior work",
    text: "Update the launch brief using what we already decided.",
  },
  {
    label: "Needs approval",
    text: "Email the launch brief to every student and publish it on the public site.",
  },
];

const AGENTS = ["supervisor", "researcher", "analyst", "writer", "reviewer", "human"];

function statusLabel(status) {
  return (
    {
      queued: "Queued",
      running: "Running",
      awaiting_human: "Needs a person",
      completed: "Completed",
      failed: "Failed",
    }[status] || status
  );
}

function formatTime(value) {
  if (!value) return "";
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function App() {
  const [page, setPage] = useState("command");
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [tasks, setTasks] = useState([]);
  const [openCount, setOpenCount] = useState(0);

  async function refreshShell() {
    try {
      const [nextHealth, nextTasks, escalations] = await Promise.all([
        api.health(),
        api.listTasks(),
        api.listEscalations("open"),
      ]);
      setHealth(nextHealth);
      setHealthError("");
      setTasks(nextTasks);
      setOpenCount(escalations.length);
    } catch (error) {
      setHealthError(error.message);
    }
  }

  useEffect(() => {
    refreshShell();
    const timer = setInterval(refreshShell, 4000);
    return () => clearInterval(timer);
  }, []);

  const current = NAV.find((item) => item.id === page) || NAV[0];

  return (
    <div className="shell">
      <header className="navbar">
        <div className="navbar-inner">
          <button className="brand" onClick={() => setPage("command")}>
            Northline<span>.</span>
          </button>
          <nav>
            {NAV.map((item) => (
              <button
                key={item.id}
                className={page === item.id ? "nav-item active" : "nav-item"}
                onClick={() => setPage(item.id)}
              >
                {item.label}
                {item.id === "escalations" && openCount > 0 ? <em>{openCount}</em> : null}
              </button>
            ))}
          </nav>
        </div>
      </header>

      <section className="hero">
        <div className="hero-inner">
          <h1>{current.title}</h1>
          <p>{current.lede}</p>
        </div>
      </section>

      <main className="stage">
        {healthError ? (
          <div className="banner bad">The API is not reachable. Start it on port 8000, then reload.</div>
        ) : null}
        {page === "command" ? <CommandPage onChanged={refreshShell} /> : null}
        {page === "runs" ? <RunsPage tasks={tasks} /> : null}
        {page === "memory" ? <MemoryPage /> : null}
        {page === "escalations" ? <EscalationsPage onChanged={refreshShell} /> : null}
      </main>

      <footer className="site-foot">
        <HealthPills health={health} error={healthError} />
      </footer>
    </div>
  );
}

function HealthPills({ health, error }) {
  if (error) return <p className="health-line bad">API offline</p>;
  if (!health) return <p className="health-line">Checking the desk…</p>;
  const items = [
    ["API", health.status === "ok"],
    ["Models", true, health.llm_mode],
    ["Database", health.checks?.database],
    ["Memory", health.checks?.memory],
    ["Queue", health.checks?.redis],
  ];
  return (
    <ul className="health">
      {items.map(([label, ok, extra]) => (
        <li key={label}>
          <i className={ok ? "dot on" : "dot"} />
          <span>{label}</span>
          <b>{extra || (ok ? "up" : "down")}</b>
        </li>
      ))}
    </ul>
  );
}

function CommandPage({ onChanged }) {
  const [objective, setObjective] = useState(SCENARIOS[0].text);
  const [taskId, setTaskId] = useState("");
  const [task, setTask] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!taskId) return undefined;
    let cancelled = false;
    let timer;
    async function poll() {
      try {
        const next = await api.getTask(taskId);
        if (cancelled) return;
        setTask(next);
        if (next.status === "queued" || next.status === "running") {
          timer = setTimeout(poll, 700);
        } else {
          onChanged();
        }
      } catch (err) {
        if (!cancelled) setError(err.message);
      }
    }
    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [taskId]);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const created = await api.createTask(objective.trim());
      setTask(created);
      setTaskId(created.id);
      onChanged();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="command-grid">
      <div className="panel composer">
        <p className="eyebrow">New request</p>
        <div className="chips">
          {SCENARIOS.map((scenario) => (
            <button
              key={scenario.label}
              className={objective === scenario.text ? "chip active" : "chip"}
              onClick={() => setObjective(scenario.text)}
            >
              {scenario.label}
            </button>
          ))}
        </div>
        <label className="field">
          <span>Request</span>
          <textarea
            value={objective}
            onChange={(event) => setObjective(event.target.value)}
            rows={7}
          />
        </label>
        <button className="primary" disabled={busy || !objective.trim()} onClick={run}>
          {busy ? "Sending…" : "Run the desk"}
        </button>
        {error ? <p className="form-error">{error}</p> : null}
      </div>

      <div className="panel run-panel">
        {task ? <RunDetail task={task} /> : <EmptyRun />}
      </div>
    </section>
  );
}

function EmptyRun() {
  return (
    <div className="empty">
      <p className="eyebrow">Live run</p>
      <h2>No run selected yet.</h2>
      <p>Start a request and the agent trace will land here as each specialist finishes.</p>
      <ol className="agent-rail idle">
        {AGENTS.slice(0, 5).map((agent) => (
          <li key={agent}>{agent}</li>
        ))}
      </ol>
    </div>
  );
}

function RunDetail({ task }) {
  const seen = useMemo(() => new Set((task.events || []).map((event) => event.agent)), [task]);
  return (
    <div className="run-detail">
      <div className="run-head">
        <div>
          <p className="eyebrow">Live run</p>
          <h2>{task.objective}</h2>
        </div>
        <StatusPill status={task.status} />
      </div>
      <ol className="agent-rail">
        {AGENTS.map((agent) => (
          <li key={agent} className={seen.has(agent) ? "seen" : ""}>
            {agent}
          </li>
        ))}
      </ol>
      {task.status === "awaiting_human" ? (
        <div className="banner warn">This run is paused. Open Escalations to approve, revise, or reject it.</div>
      ) : null}
      {task.result ? (
        <div className="result">
          <p className="eyebrow">Result</p>
          <pre>{task.result}</pre>
          {task.confidence != null ? <small>Confidence {Math.round(task.confidence * 100)}%</small> : null}
        </div>
      ) : null}
      <div className="timeline">
        <p className="eyebrow">Trace</p>
        {(task.events || []).map((event) => (
          <TraceEvent key={`${event.seq}-${event.agent}`} event={event} />
        ))}
        {task.status === "queued" || task.status === "running" ? (
          <p className="pulse">The desk is still working…</p>
        ) : null}
      </div>
      {task.error ? <div className="banner bad">{task.error}</div> : null}
    </div>
  );
}

function StatusPill({ status }) {
  return <span className={`pill ${status}`}>{statusLabel(status)}</span>;
}

function TraceEvent({ event }) {
  const [open, setOpen] = useState(false);
  const detail = event.detail || "";
  const long = detail.length > 220;
  return (
    <article className="event">
      <header>
        <span className={`agent-tag ${event.agent}`}>{event.agent}</span>
        <strong>{event.title}</strong>
      </header>
      {detail ? <p>{open || !long ? detail : `${detail.slice(0, 220)}…`}</p> : null}
      {long ? (
        <button className="text-button" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show more"}
        </button>
      ) : null}
    </article>
  );
}

function MemoryCard({ item, meta }) {
  const [open, setOpen] = useState(false);
  const content = item.content || "";
  const long = content.length > 240;
  return (
    <article className="card">
      <header>
        <span>{item.kind}</span>
        <small>{meta}</small>
      </header>
      <p>{open || !long ? content : `${content.slice(0, 240)}…`}</p>
      {long ? (
        <button className="text-button" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show more"}
        </button>
      ) : null}
    </article>
  );
}

function RunsPage({ tasks }) {
  const [selected, setSelected] = useState(null);

  async function open(id) {
    setSelected(await api.getTask(id));
  }

  return (
    <section className="split">
      <div className="panel">
        <p className="eyebrow">History</p>
        <div className="run-list">
          {tasks.length === 0 ? <p className="muted">No runs yet.</p> : null}
          {tasks.map((task) => (
            <button
              key={task.id}
              className={selected?.id === task.id ? "run-row active" : "run-row"}
              onClick={() => open(task.id)}
            >
              <StatusPill status={task.status} />
              <span>{task.objective}</span>
              <small>{formatTime(task.created_at)}</small>
            </button>
          ))}
        </div>
      </div>
      <div className="panel run-panel">
        {selected ? <RunDetail task={selected} /> : <div className="empty"><h2>Select a run</h2><p>Open a row to read the trace and the final answer.</p></div>}
      </div>
    </section>
  );
}

function MemoryPage() {
  const [query, setQuery] = useState("launch brief");
  const [hits, setHits] = useState(null);
  const [recent, setRecent] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    api.listMemory().then(setRecent).catch((err) => setError(err.message));
  }, []);

  async function search() {
    setError("");
    try {
      setHits(await api.searchMemory(query));
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <section className="stack">
      <div className="panel">
        <p className="eyebrow">Recall</p>
        <div className="search-row">
          <input value={query} onChange={(event) => setQuery(event.target.value)} />
          <button className="primary" onClick={search}>Search</button>
        </div>
        {error ? <p className="form-error">{error}</p> : null}
        {hits ? (
          <div className="cards">
            {hits.length === 0 ? <p className="muted">No memories matched.</p> : null}
            {hits.map((hit) => (
              <MemoryCard
                key={hit.id}
                item={hit}
                meta={hit.distance == null ? "" : `distance ${hit.distance.toFixed(3)}`}
              />
            ))}
          </div>
        ) : null}
      </div>
      <div className="panel">
        <p className="eyebrow">Ledger</p>
        <h2>Recent records</h2>
        <div className="cards">
          {recent.map((item) => (
            <MemoryCard key={item.id} item={item} meta={formatTime(item.created_at)} />
          ))}
        </div>
      </div>
    </section>
  );
}

function EscalationsPage({ onChanged }) {
  const [items, setItems] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [notes, setNotes] = useState({});
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");

  async function load() {
    setItems(await api.listEscalations("open"));
    setLoaded(true);
  }

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, []);

  async function decide(id, action) {
    setBusyId(id);
    setError("");
    try {
      await api.resolveEscalation(id, action, notes[id] || "");
      await load();
      onChanged();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyId("");
    }
  }

  return (
    <section className="stack">
      <div className="panel">
        <p className="eyebrow">Human gate</p>
        <p className="lede">
          Approving records the decision. The desk still does not send, publish, or delete anything on its own.
        </p>
        {error ? <p className="form-error">{error}</p> : null}
        {!loaded ? <p className="muted">Loading the queue…</p> : null}
        {loaded && items.length === 0 ? (
          <div className="empty compact">
            <h2>Nothing is waiting.</h2>
            <p>Risky requests will pause here until someone decides.</p>
          </div>
        ) : null}
        <div className="cards">
          {items.map((item) => (
            <article key={item.id} className="card escalation">
              <header>
                <span>{item.reason}</span>
                <small>{formatTime(item.created_at)}</small>
              </header>
              <h2>{item.summary}</h2>
              <p>{item.proposed_action}</p>
              <label className="field">
                <span>Note</span>
                <input
                  value={notes[item.id] || ""}
                  onChange={(event) => setNotes({ ...notes, [item.id]: event.target.value })}
                  placeholder="Optional note for the resumed run"
                />
              </label>
              <div className="decision-row">
                <button className="primary" disabled={busyId === item.id} onClick={() => decide(item.id, "approve")}>
                  Approve
                </button>
                <button className="ghost" disabled={busyId === item.id} onClick={() => decide(item.id, "revise")}>
                  Revise
                </button>
                <button className="danger" disabled={busyId === item.id} onClick={() => decide(item.id, "reject")}>
                  Reject
                </button>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
