async function request(path, options = {}) {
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
