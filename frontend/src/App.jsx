import { useEffect, useState } from "react"; // React state and lifecycle hooks
import {
  approveAction,
  fetchIncidents,
  fetchPresets,
  rejectAction,
  runTriage,
} from "./api.js"; // Backend API helper functions

export default function App() {
  const [presets, setPresets] = useState([]); // Sample alerts loaded from /api/presets
  const [selectedPresetId, setSelectedPresetId] = useState(""); // Currently chosen preset alert_id
  const [alertJson, setAlertJson] = useState(""); // Editable JSON text in the Incident Trigger box
  const [incidents, setIncidents] = useState([]); // All triaged incident bundles from /api/incidents
  const [activeBundle, setActiveBundle] = useState(null); // Currently selected incident bundle on dashboard
  const [reviewer, setReviewer] = useState("oncall-sre"); // Reviewer name sent with HITL Approve/Reject
  const [loading, setLoading] = useState(false); // Spinner/disabled state while agents run
  const [actionBusyId, setActionBusyId] = useState(""); // Tracks which HITL button is currently submitting
  const [error, setError] = useState(""); // Error banner message

  // Load sample presets and any existing triaged incidents once when page opens
  useEffect(() => {
    async function init() {
      try {
        const [presetList, historyList] = await Promise.all([fetchPresets(), fetchIncidents()]);
        setPresets(presetList); // Save preset alerts for dropdown
        if (presetList.length > 0) {
          setSelectedPresetId(presetList[0].alert_id); // Select first preset by default
          setAlertJson(JSON.stringify(presetList[0], null, 2)); // Pre-fill editor with formatted JSON
        }
        setIncidents(historyList); // Save incident history
        if (historyList.length > 0) {
          setActiveBundle(historyList[0]); // Show latest triaged incident
        }
      } catch (err) {
        setError(`Could not reach FastAPI backend: ${err.message}`); // Friendly error if API isn't running
      }
    }
    init(); // Run startup fetch
  }, []);

  // Update the JSON textarea whenever the user switches the preset dropdown
  function handlePresetChange(event) {
    const nextId = event.target.value; // Selected alert_id
    setSelectedPresetId(nextId); // Save dropdown value
    const match = presets.find((item) => item.alert_id === nextId); // Find matching preset object
    if (match) {
      setAlertJson(JSON.stringify(match, null, 2)); // Fill textarea with that preset's JSON
    }
  }

  // Trigger POST /api/triage with the JSON currently in the Incident Trigger editor
  async function handleRunTriage() {
    setError(""); // Clear previous error banner
    let parsedAlert; // Will hold validated JSON object
    try {
      parsedAlert = JSON.parse(alertJson); // Parse JSON from textarea
    } catch {
      setError("Invalid Alert JSON syntax. Please check commas and quotes."); // Guard bad JSON
      return;
    }

    setLoading(true); // Disable button while ADK agents run
    try {
      const bundle = await runTriage(parsedAlert); // Call FastAPI -> ADK -> RemediationGuard
      setActiveBundle(bundle); // Display new RCA report immediately
      setIncidents((prev) => [bundle, ...prev.filter((i) => i.incident_id !== bundle.incident_id)]); // Prepend to history
    } catch (err) {
      setError(err.message); // Show backend error if triage failed
    } finally {
      setLoading(false); // Re-enable Run Triage button
    }
  }

  // Handle human operator clicking Approve or Reject on a risky remediation action
  async function handleDecision(actionId, decisionType) {
    setError(""); // Clear errors
    setActionBusyId(actionId); // Lock buttons for this action during API call
    try {
      const result =
        decisionType === "approve"
          ? await approveAction(actionId, reviewer, "Approved via TracePilot React Console")
          : await rejectAction(actionId, reviewer, "Rejected via TracePilot React Console");

      const updatedBundle = result.incident; // Backend returns refreshed incident bundle
      setActiveBundle(updatedBundle); // Update dashboard immediately
      setIncidents((prev) =>
        prev.map((item) => (item.incident_id === updatedBundle.incident_id ? updatedBundle : item))
      ); // Keep left-hand incident history in sync
    } catch (err) {
      setError(err.message); // Show HTTP 404/409 error if state changed
    } finally {
      setActionBusyId(""); // Unlock buttons
    }
  }

  const record = activeBundle?.record; // Shorthand for TriageRecord (alert + report)
  const report = record?.report; // Shorthand for RootCauseReport
  const citationChecks = activeBundle?.citation_checks || []; // Deterministic grounding check list
  const auditLog = activeBundle?.audit_log || []; // Chronological HITL audit events
  const toolCalls = report?.telemetry?.tool_calls || []; // Ordered tool names from TraceRecorder

  // Count how many tools each specialist agent executed in this run
  const logToolCount = toolCalls.filter((t) => t === "search_logs" || t === "get_stack_trace").length;
  const metricsToolCount = toolCalls.filter(
    (t) => t === "get_latency_cpu_metrics" || t === "check_service_health"
  ).length;
  const runbookToolCount = toolCalls.filter((t) => t === "search_runbooks").length;

  return (
    <div className="app-shell">
      <header className="header">
        <div>
          <h1>TracePilot — SRE Triage Console</h1>
          <p className="subtitle">
            Google ADK ParallelInvestigator + TriageCoordinator + RemediationGuard (HITL)
          </p>
        </div>
        <div className="header-right">
          <span className="badge badge-ok">
            <span className="status-dot" />
            API Ready
          </span>
          <span className="badge">Incidents: {incidents.length}</span>
        </div>
      </header>

      {error && <div className="error-banner">{error}</div>}

      <div className="layout">
        {/* LEFT COLUMN: Incident Trigger + History */}
        <aside>
          <section className="card">
            <h2>1. Incident Trigger</h2>
            <label className="label" htmlFor="preset-select">
              Preset Incident Scenario
            </label>
            <select id="preset-select" value={selectedPresetId} onChange={handlePresetChange}>
              {presets.map((preset) => (
                <option key={preset.alert_id} value={preset.alert_id}>
                  {preset.service} — {preset.title}
                </option>
              ))}
            </select>

            <label className="label" htmlFor="alert-json">
              Alert Payload (Editable JSON)
            </label>
            <textarea
              id="alert-json"
              value={alertJson}
              onChange={(e) => setAlertJson(e.target.value)}
            />

            <button className="btn btn-primary" onClick={handleRunTriage} disabled={loading}>
              {loading ? "Running 3 Parallel Agents..." : "Run Triage"}
            </button>
          </section>

          {incidents.length > 0 && (
            <section className="card">
              <h2>Recent Triage Runs</h2>
              <div className="history-list">
                {incidents.map((item) => (
                  <button
                    key={item.incident_id}
                    className={`history-btn ${
                      activeBundle?.incident_id === item.incident_id ? "active" : ""
                    }`}
                    onClick={() => setActiveBundle(item)}
                  >
                    <strong>{item.record.alert.service}</strong>
                    <div className="subtitle">{item.record.report.category}</div>
                  </button>
                ))}
              </div>
            </section>
          )}
        </aside>

        {/* RIGHT COLUMN: RCA Dashboard + Grounded Citations + HITL Controls */}
        <main>
          {!report ? (
            <section className="card">
              <h2>2. RCA Dashboard</h2>
              <p className="subtitle">
                Select a preset alert on the left and click <strong>Run Triage</strong> to watch
                LogAnalyzerAgent, MetricsAgent, and RunbookRAGAgent investigate in parallel.
              </p>
            </section>
          ) : (
            <>
              {/* Parallel Agent Pipeline Strip */}
              <div className="agent-strip">
                <span className="agent-pill">
                  <span className="agent-pill-check">✓</span>
                  LogAnalyzer · {logToolCount} tools
                </span>
                <span className="agent-pill">
                  <span className="agent-pill-check">✓</span>
                  Metrics · {metricsToolCount} tools
                </span>
                <span className="agent-pill">
                  <span className="agent-pill-check">✓</span>
                  RunbookRAG · {runbookToolCount} tools
                </span>
                <span className="agent-arrow">→</span>
                <span className="agent-pill badge-ok">TriageCoordinator</span>
              </div>

              {/* RCA Summary + Telemetry */}
              <section className="card">
                <h2>2. Root-Cause Analysis (RCA)</h2>
                <div className="badge-row">
                  <span className="badge badge-danger">{record.alert.severity.toUpperCase()}</span>
                  <span className="badge">{report.category}</span>
                  <span className="badge badge-ok">
                    Confidence: {Math.round(report.confidence * 100)}%
                  </span>
                  <span className="badge">Service: {record.alert.service}</span>
                </div>

                <p>
                  <strong>Summary:</strong> {report.summary}
                </p>
                <p>
                  <strong>Root Cause:</strong> {report.root_cause}
                </p>
                <p className="subtitle">
                  <strong>Affected Services:</strong>{" "}
                  {report.affected_services.join(", ") || record.alert.service}
                </p>

                <div className="telemetry-grid">
                  <div className="metric-box">
                    <small>Latency</small>
                    <strong>{report.telemetry.duration_ms} ms</strong>
                  </div>
                  <div className="metric-box">
                    <small>Total Tokens</small>
                    <strong>{report.telemetry.total_tokens}</strong>
                  </div>
                  <div className="metric-box">
                    <small>Est. Cost</small>
                    <strong>${report.telemetry.estimated_cost_usd}</strong>
                  </div>
                  <div className="metric-box">
                    <small>Tools Called</small>
                    <strong>{report.telemetry.tool_calls.length}</strong>
                  </div>
                </div>

                {report.telemetry.tool_calls.length > 0 && (
                  <p className="subtitle" style={{ marginTop: "10px" }}>
                    <strong>Tool Trajectory:</strong> {report.telemetry.tool_calls.join(" -> ")}
                  </p>
                )}
              </section>

              {/* Grounded Citations Viewer */}
              <section className="card">
                <h2>3. Grounded Citations ({citationChecks.length})</h2>
                {citationChecks.length === 0 ? (
                  <p className="subtitle">No citations returned by coordinator.</p>
                ) : (
                  citationChecks.map((item, idx) => (
                    <div className="item-card" key={`${item.tool_name}-${idx}`}>
                      <div className="badge-row" style={{ marginBottom: "4px" }}>
                        <span className="badge">{item.source_type}</span>
                        <span className="badge">tool: {item.tool_name}</span>
                        <span className={`badge ${item.grounded ? "badge-ok" : "badge-danger"}`}>
                          {item.grounded ? "VERIFIED IN TOOL OUTPUT" : "UNGROUNDED"}
                        </span>
                      </div>
                      <code className="code-excerpt">{item.raw_excerpt}</code>
                    </div>
                  ))
                )}
              </section>

              {/* HITL Remediation Guard Controls */}
              <section className="card">
                <h2>4. RemediationGuard (HITL Approval Gate)</h2>
                <label className="label" htmlFor="reviewer-input">
                  Reviewer Identity
                </label>
                <input
                  id="reviewer-input"
                  value={reviewer}
                  onChange={(e) => setReviewer(e.target.value)}
                  placeholder="oncall-sre"
                />

                {report.recommended_remediations.length === 0 ? (
                  <p className="subtitle">No remediation actions proposed.</p>
                ) : (
                  report.recommended_remediations.map((action) => {
                    const isPending = action.status === "pending_approval"; // Only pending actions show buttons
                    const statusBadgeClass =
                      action.status === "approved" || action.status === "auto_executed"
                        ? "badge-ok"
                        : action.status === "rejected"
                          ? "badge-danger"
                          : "badge-warn";

                    return (
                      <div className="item-card" key={action.action_id}>
                        <div className="badge-row" style={{ marginBottom: "6px" }}>
                          <span className="badge">{action.action_type}</span>
                          <span
                            className={`badge ${
                              action.risk_level === "high" ? "badge-danger" : "badge-ok"
                            }`}
                          >
                            risk: {action.risk_level}
                          </span>
                          <span className={`badge ${statusBadgeClass}`}>{action.status}</span>
                          <span className="badge">target: {action.target_service}</span>
                        </div>

                        <div>{action.rationale}</div>

                        {action.parameters.length > 0 && (
                          <div className="subtitle" style={{ marginTop: "4px" }}>
                            Params:{" "}
                            {action.parameters.map((p) => `${p.key}=${p.value}`).join(", ")}
                          </div>
                        )}

                        {isPending && (
                          <div className="action-buttons">
                            <button
                              className="btn btn-approve"
                              disabled={actionBusyId === action.action_id}
                              onClick={() => handleDecision(action.action_id, "approve")}
                            >
                              Approve & Execute
                            </button>
                            <button
                              className="btn btn-reject"
                              disabled={actionBusyId === action.action_id}
                              onClick={() => handleDecision(action.action_id, "reject")}
                            >
                              Reject
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}

                {auditLog.length > 0 && (
                  <>
                    <h3 style={{ fontSize: "0.95rem", marginTop: "16px" }}>HITL Audit Log</h3>
                    {auditLog.map((entry, idx) => (
                      <div className="subtitle" key={`${entry.action_id}-${idx}`}>
                        [{entry.event}] {entry.action_type} ({entry.action_id}) by{" "}
                        <strong>{entry.reviewer}</strong> — {entry.comment}
                      </div>
                    ))}
                  </>
                )}
              </section>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
