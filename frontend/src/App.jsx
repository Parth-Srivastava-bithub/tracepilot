import { useEffect, useState } from "react"; // React state and lifecycle hooks
import {
  approveAction,
  fetchIncidents,
  fetchPresets,
  fetchWatchdogAlerts,
  rejectAction,
  streamTriage,
} from "./api.js"; // FastAPI client helpers

export default function App() {
  const [presets, setPresets] = useState([]); // Available services/alerts from /api/presets
  const [selectedPresetId, setSelectedPresetId] = useState(""); // Active preset dropdown value
  const [alertJson, setAlertJson] = useState(""); // Editable JSON inside collapsible Advanced box
  const [showAdvanced, setShowAdvanced] = useState(false); // Keep JSON tucked away by default
  const [selectedModel, setSelectedModel] = useState("groq/openai/gpt-oss-120b"); // Active LLM model
  const [apiKeys, setApiKeys] = useState({ groq: "", openai: "", gemini: "" }); // Remember key per provider
  const [activeTab, setActiveTab] = useState("summary"); // "summary" | "logs"
  const [incidents, setIncidents] = useState([]); // Triage history list
  const [activeBundle, setActiveBundle] = useState(null); // Currently viewed incident bundle
  const [reviewer, setReviewer] = useState("oncall-sre"); // Operator name for HITL audit log
  const [loading, setLoading] = useState(false); // True while ADK agents run
  const [streamEvents, setStreamEvents] = useState([]); // Live SSE agent thinking/tool-call feed
  const [watchdogAlerts, setWatchdogAlerts] = useState([]); // Zero-LLM-cost container alerts
  const [actionBusyId, setActionBusyId] = useState(""); // Active HITL button lock
  const [error, setError] = useState(""); // Error banner string

  // Load presets and existing incident history once on page mount
  useEffect(() => {
    async function init() {
      try {
        const [presetList, historyList, wdAlerts] = await Promise.all([
          fetchPresets(),
          fetchIncidents(),
          fetchWatchdogAlerts().catch(() => []),
        ]);
        setPresets(presetList);
        setWatchdogAlerts(wdAlerts);
        if (presetList.length > 0) {
          setSelectedPresetId(presetList[0].alert_id);
          setAlertJson(JSON.stringify(presetList[0], null, 2));
        }
        setIncidents(historyList);
        if (historyList.length > 0) {
          setActiveBundle(historyList[0]);
        }
      } catch (err) {
        setError(`Could not reach FastAPI backend: ${err.message}`);
      }
    }
    init();
  }, []);

  // Update hidden/collapsible JSON whenever dropdown changes
  function handlePresetChange(event) {
    const nextId = event.target.value;
    setSelectedPresetId(nextId);
    const match = presets.find((item) => item.alert_id === nextId);
    if (match) {
      setAlertJson(JSON.stringify(match, null, 2));
    }
  }

  // Derive active provider key ("groq" | "openai" | "gemini") from selectedModel
  const activeProvider = selectedModel.startsWith("openai/")
    ? "openai"
    : selectedModel.startsWith("gemini/")
      ? "gemini"
      : "groq";
  const currentApiKey = apiKeys[activeProvider] || "";

  // Run POST /api/triage and switch straight to Tab 1 (Summary & Fix)
  async function handleRunTriage() {
    setError("");
    let parsedAlert;
    try {
      parsedAlert = JSON.parse(alertJson);
    } catch {
      setError("Invalid Alert JSON. Open 'Advanced / Custom JSON' to fix syntax.");
      return;
    }

    setLoading(true);
    setStreamEvents([]);
    try {
      const bundle = await streamTriage(parsedAlert, {
        model: selectedModel,
        apiKey: currentApiKey,
        onEvent: (evt) => {
          if (evt.type !== "complete") {
            setStreamEvents((prev) => [...prev, evt]);
          }
        },
      });
      if (bundle) {
        setActiveBundle(bundle);
        setActiveTab("summary");
        setIncidents((prev) => [bundle, ...prev.filter((i) => i.incident_id !== bundle.incident_id)]);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  // Approve or Reject a PENDING_APPROVAL remediation action
  async function handleDecision(actionId, decisionType) {
    setError("");
    setActionBusyId(actionId);
    try {
      const result =
        decisionType === "approve"
          ? await approveAction(actionId, reviewer, "Approved via TracePilot Console")
          : await rejectAction(actionId, reviewer, "Rejected via TracePilot Console");

      const updatedBundle = result.incident;
      setActiveBundle(updatedBundle);
      setIncidents((prev) =>
        prev.map((item) => (item.incident_id === updatedBundle.incident_id ? updatedBundle : item))
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setActionBusyId("");
    }
  }

  const record = activeBundle?.record;
  const report = record?.report;
  const citationChecks = activeBundle?.citation_checks || [];
  const auditLog = activeBundle?.audit_log || [];
  const toolCalls = report?.telemetry?.tool_calls || [];

  const isHealthy = report?.category === "unknown";
  // Only show log excerpts under "Bugs & Errors Found" when an actual issue was detected (not healthy 200 OK logs)
  const bugFindings = isHealthy
    ? []
    : citationChecks.filter((c) => c.source_type === "log" && !/200 OK/i.test(c.raw_excerpt));

  const logToolCount = toolCalls.filter((t) => t === "search_logs" || t === "get_stack_trace").length;
  const metricsToolCount = toolCalls.filter(
    (t) => t === "get_latency_cpu_metrics" || t === "check_service_health"
  ).length;
  const runbookToolCount = toolCalls.filter((t) => t === "search_runbooks").length;

  return (
    <div className="app-shell">
      {/* Slim Frosted Top Bar */}
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">TP</span>
          <div>
            <h1>TracePilot</h1>
            <div className="brand-sub">AI Incident & Bug Diagnostic Console</div>
          </div>
        </div>
        <div className="topbar-right">
          {watchdogAlerts.length > 0 && (
            <span className="badge badge-danger">Watchdog: {watchdogAlerts.length} Down</span>
          )}
          <span className="badge badge-ok">
            <span className="status-dot" />
            API Ready
          </span>
          <span className="badge">{incidents.length} Runs</span>
        </div>
      </header>

      {error && <div className="error-banner">{error}</div>}

      <div className="layout">
        {/* LEFT SIDEBAR: Simple Trigger + Recent Checks */}
        <aside>
          <section className="card">
            <h2 className="card-title">Run Triage</h2>
            <label className="label" htmlFor="preset-select">
              Service / Container
            </label>
            <select id="preset-select" value={selectedPresetId} onChange={handlePresetChange}>
              {presets.map((preset) => (
                <option key={preset.alert_id} value={preset.alert_id}>
                  {preset.service}
                </option>
              ))}
            </select>

            <label className="label" htmlFor="model-select">
              Model
            </label>
            <select
              id="model-select"
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
            >
              <option value="groq/openai/gpt-oss-120b">Groq · GPT-OSS-120B (default)</option>
              <option value="groq/openai/gpt-oss-20b">Groq · GPT-OSS-20B (fast)</option>
              <option value="groq/llama-3.3-70b-versatile">Groq · Llama 3.3 70B</option>
              <option value="openai/gpt-4o-mini">OpenAI · GPT-4o mini</option>
              <option value="openai/gpt-4o">OpenAI · GPT-4o</option>
              <option value="gemini/gemini-2.5-flash">Gemini · 2.5 Flash</option>
              <option value="gemini/gemini-2.5-pro">Gemini · 2.5 Pro</option>
            </select>

            <label className="label" htmlFor="api-key-input">
              {activeProvider.toUpperCase()} API Key (optional BYOK)
            </label>
            <input
              id="api-key-input"
              type="password"
              value={currentApiKey}
              onChange={(e) =>
                setApiKeys((prev) => ({ ...prev, [activeProvider]: e.target.value }))
              }
              placeholder={`Leave empty to use server ${activeProvider.toUpperCase()} key`}
            />

            <button
              type="button"
              className="collapse-toggle"
              onClick={() => setShowAdvanced((v) => !v)}
            >
              {showAdvanced ? "▾ Hide Advanced / Custom JSON" : "▸ Advanced / Custom JSON"}
            </button>

            {showAdvanced && (
              <textarea
                id="alert-json"
                value={alertJson}
                onChange={(e) => setAlertJson(e.target.value)}
              />
            )}

            <button className="btn btn-primary" onClick={handleRunTriage} disabled={loading}>
              {loading ? "Analyzing Logs & Health..." : "Run Triage"}
            </button>
          </section>

          {incidents.length > 0 && (
            <section className="card">
              <h2 className="card-title">Recent Checks</h2>
              <div className="history-list">
                {incidents.map((item) => {
                  const healthy = item.record.report.category === "unknown";
                  return (
                    <button
                      key={item.incident_id}
                      className={`history-btn ${
                        activeBundle?.incident_id === item.incident_id ? "active" : ""
                      } ${healthy ? "healthy" : ""}`}
                      onClick={() => setActiveBundle(item)}
                    >
                      <div style={{ fontWeight: 600, fontSize: "0.86rem" }}>
                        {item.record.alert.service}
                      </div>
                      <div className="muted-text" style={{ fontSize: "0.76rem" }}>
                        {healthy ? "Healthy" : item.record.report.category}
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          )}
        </aside>

        {/* RIGHT MAIN WORKSPACE */}
        <main>
          {loading && streamEvents.length > 0 && (
            <section className="card">
              <h2 className="card-title">Live Agent Stream</h2>
              {streamEvents.map((evt, idx) => (
                <div className="muted-text" key={idx} style={{ fontFamily: "monospace", fontSize: "0.78rem" }}>
                  {evt.type === "tool_call"
                    ? `• [${evt.agent}] ${evt.tool}(${JSON.stringify(evt.args)})`
                    : `• ${evt.message}`}
                </div>
              ))}
            </section>
          )}
          {!report ? (
            <section className="card">
              <h2 className="card-title">Ready to Diagnose</h2>
              <p className="muted-text">
                Select a service on the left and click <strong>Run Triage</strong>. TracePilot will
                inspect logs, metrics, and runbooks in parallel and show a plain-English summary,
                detected bugs, and recommended fixes.
              </p>
            </section>
          ) : (
            <>
              {/* Two-Tab Navigation */}
              <div className="tab-bar">
                <button
                  className={`tab-btn ${activeTab === "summary" ? "active" : ""}`}
                  onClick={() => setActiveTab("summary")}
                >
                  Summary & Fix
                </button>
                <button
                  className={`tab-btn ${activeTab === "logs" ? "active" : ""}`}
                  onClick={() => setActiveTab("logs")}
                >
                  Logs & Raw Bugs ({citationChecks.length})
                </button>
              </div>

              {activeTab === "summary" ? (
                <>
                  {/* Status Verdict Banner */}
                  <section className={`verdict-banner ${isHealthy ? "verdict-ok" : "verdict-warn"}`}>
                    <div className="verdict-top">
                      <div>
                        <h2 className="verdict-title">
                          {isHealthy
                            ? `Healthy — No Active Failure on ${record.alert.service}`
                            : `Issue Detected — ${report.category.replaceAll("_", " ")}`}
                        </h2>
                        <p className="verdict-sub">
                          {record.alert.service} · {report.summary}
                        </p>
                      </div>
                      <div className="badge-row">
                        <span className={`badge ${isHealthy ? "badge-ok" : "badge-danger"}`}>
                          {record.alert.severity.toUpperCase()}
                        </span>
                        <span className="badge badge-ok">
                          {Math.round(report.confidence * 100)}% sure
                        </span>
                      </div>
                    </div>
                  </section>

                  {/* Plain-English Root Cause */}
                  <section className="card">
                    <h2 className="card-title">What Happened</h2>
                    <p style={{ margin: 0, fontSize: "0.93rem" }}>{report.root_cause}</p>
                  </section>

                  {/* Dedicated Bugs & Errors Found Card */}
                  <section className="card">
                    <h2 className="card-title">Bugs & Errors Found ({bugFindings.length})</h2>
                    {bugFindings.length === 0 ? (
                      <p className="muted-text" style={{ margin: 0 }}>
                        No error lines found in recent logs.
                      </p>
                    ) : (
                      bugFindings.map((bug, idx) => (
                        <div className="bug-row" key={`${bug.tool_name}-${idx}`}>
                          <span className="bug-num">{idx + 1}</span>
                          <div>
                            <div className="bug-text">{bug.raw_excerpt}</div>
                            <div className="bug-meta">
                              {bug.grounded ? "Verified in tool output" : "Ungrounded"} ·{" "}
                              {bug.tool_name}
                            </div>
                          </div>
                        </div>
                      ))
                    )}
                  </section>

                  {/* Recommended Fix (HITL Approval Gate) */}
                  <section className="card">
                    <h2 className="card-title">Recommended Fix (Human Approval)</h2>
                    <label className="label" htmlFor="reviewer-input">
                      Reviewer Name
                    </label>
                    <input
                      id="reviewer-input"
                      value={reviewer}
                      onChange={(e) => setReviewer(e.target.value)}
                      style={{ maxWidth: "240px" }}
                    />

                    {report.recommended_remediations.length === 0 ? (
                      <p className="muted-text">No remediation actions proposed.</p>
                    ) : (
                      report.recommended_remediations.map((action) => {
                        const isPending = action.status === "pending_approval";
                        const statusClass =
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
                                {action.risk_level} risk
                              </span>
                              <span className={`badge ${statusClass}`}>{action.status}</span>
                            </div>

                            <div style={{ fontSize: "0.9rem" }}>{action.rationale}</div>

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
                      <div style={{ marginTop: "12px" }}>
                        <div className="card-title">Audit Trail</div>
                        {auditLog.map((entry, idx) => (
                          <div className="muted-text" key={`${entry.action_id}-${idx}`}>
                            [{entry.event}] {entry.action_type} by <strong>{entry.reviewer}</strong>{" "}
                            — {entry.comment}
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                </>
              ) : (
                <>
                  {/* TAB 2: Logs & Raw Bugs + Telemetry */}
                  <div className="agent-strip">
                    <span className="agent-pill">
                      <span className="agent-check">✓</span>
                      LogAnalyzer · {logToolCount}
                    </span>
                    <span className="agent-pill">
                      <span className="agent-check">✓</span>
                      Metrics · {metricsToolCount}
                    </span>
                    <span className="agent-pill">
                      <span className="agent-check">✓</span>
                      RunbookRAG · {runbookToolCount}
                    </span>
                    <span className="agent-arrow">→</span>
                    <span className="agent-pill badge-ok">TriageCoordinator</span>
                  </div>

                  <section className="card">
                    <h2 className="card-title">Diagnostic Telemetry</h2>
                    <div className="telemetry-grid">
                      <div className="metric-box">
                        <small>Latency</small>
                        <strong>{Math.round(report.telemetry.duration_ms)} ms</strong>
                      </div>
                      <div className="metric-box">
                        <small>Tokens</small>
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
                    {toolCalls.length > 0 && (
                      <p className="muted-text" style={{ marginTop: "10px", marginBottom: 0 }}>
                        <strong>Trajectory:</strong> {toolCalls.join(" → ")}
                      </p>
                    )}
                  </section>

                  <section className="card">
                    <h2 className="card-title">All Grounded Evidence ({citationChecks.length})</h2>
                    {citationChecks.length === 0 ? (
                      <p className="muted-text">No raw citations returned.</p>
                    ) : (
                      citationChecks.map((item, idx) => (
                        <div className="item-card" key={`${item.tool_name}-${idx}`}>
                          <div className="badge-row">
                            <span className="badge">{item.source_type}</span>
                            <span className="badge">{item.tool_name}</span>
                            <span
                              className={`badge ${item.grounded ? "badge-ok" : "badge-danger"}`}
                            >
                              {item.grounded ? "VERIFIED" : "UNGROUNDED"}
                            </span>
                          </div>
                          <code className="code-excerpt">{item.raw_excerpt}</code>
                        </div>
                      ))
                    )}
                  </section>
                </>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
