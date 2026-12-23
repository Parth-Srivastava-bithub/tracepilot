// Small fetch wrapper connecting the React dashboard to our FastAPI backend (/api/*)

const API_BASE = "/api"; // Vite proxies /api requests to http://127.0.0.1:8000 in dev mode

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" }, // Always send and expect JSON
    ...options, // Merge method, body, etc.
  });

  const data = await response.json().catch(() => ({})); // Parse JSON body safely
  if (!response.ok) {
    // Surface FastAPI error detail string to the UI banner
    throw new Error(data.detail || `Request failed with status ${response.status}`);
  }
  return data; // Return parsed JSON payload
}

export function fetchPresets() {
  return request("/presets"); // Load sample incident alerts from data/incidents/
}

export function fetchIncidents() {
  return request("/incidents"); // Load previously triaged incident bundles
}

export function runTriage(alertPayload, { model = "", apiKey = "" } = {}) {
  const headers = {}; // Optional BYOK headers sent per request (never saved on server)
  if (model) headers["X-TracePilot-Model"] = model;
  if (apiKey) headers["X-TracePilot-Api-Key"] = apiKey;

  return request("/triage", {
    method: "POST", // Trigger ADK ParallelInvestigator + TriageCoordinator
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(alertPayload), // Send AlertPayload JSON
  });
}

export function approveAction(actionId, reviewer, comment = "") {
  return request(`/approvals/${encodeURIComponent(actionId)}/approve`, {
    method: "POST", // Approve a PENDING_APPROVAL risky remediation
    body: JSON.stringify({ reviewer, comment }), // Send ApprovalDecision JSON
  });
}

export function rejectAction(actionId, reviewer, comment = "") {
  return request(`/approvals/${encodeURIComponent(actionId)}/reject`, {
    method: "POST", // Reject a PENDING_APPROVAL risky remediation
    body: JSON.stringify({ reviewer, comment }), // Send ApprovalDecision JSON
  });
}
