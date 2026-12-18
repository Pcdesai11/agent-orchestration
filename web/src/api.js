const STATE_KEY = "northline-desk-state";

let browserStore = null;
let queue = Promise.resolve();

function enqueue(work) {
  const run = queue.then(work, work);
  queue = run.catch(() => {});
  return run;
}

async function detectStore() {
  if (browserStore !== null) return browserStore;
  const response = await fetch("/health");
  if (!response.ok) {
    browserStore = false;
    return browserStore;
  }
  const health = await response.json();
  browserStore = health.persistence === "browser";
  return browserStore;
}

async function direct(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  return response.json();
}

async function carried(path, options = {}) {
  const method = options.method || "GET";
  const body = options.body ? JSON.parse(options.body) : null;
  const raw = localStorage.getItem(STATE_KEY);
  const state = raw ? JSON.parse(raw) : null;
  const response = await fetch("/desk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, method, body, state }),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  const payload = await response.json();
  localStorage.setItem(STATE_KEY, JSON.stringify(payload.state));
  return payload.result;
}

async function request(path, options = {}) {
  return enqueue(async () => {
    const carriedState = await detectStore();
    if (carriedState) return carried(path, options);
    return direct(path, options);
  });
}

export const api = {
  health: () => request("/health"),
  listTasks: () => request("/tasks"),
  getTask: (id) => request(`/tasks/${id}`),
  createTask: (objective) =>
    request("/tasks", { method: "POST", body: JSON.stringify({ objective }) }),
  listMemory: () => request("/memory"),
  searchMemory: (query) =>
    request("/memory/search", {
      method: "POST",
      body: JSON.stringify({ query, limit: 6 }),
    }),
  listEscalations: (status = "open") =>
    request(`/escalations?status=${encodeURIComponent(status)}`),
  resolveEscalation: (id, action, note) =>
    request(`/escalations/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ action, note }),
    }),
};
