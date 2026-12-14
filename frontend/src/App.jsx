import React, { useEffect, useState } from "react";
import { useChatStream } from "./hooks/useChatStream.js";

const CATEGORIES = [
  "access_auth",
  "hardware",
  "software",
  "network",
  "facilities",
  "billing_hr",
  "manual_triage"
];

const PRIORITIES = ["low", "medium", "high", "critical"];

export default function App() {
  const [title, setTitle] = useState("VPN disconnects every 10 minutes on MacBook");
  const [description, setDescription] = useState(
    "User john.doe@corp.example called +1-415-555-0144 reporting repeated VPN drops when switching conference rooms."
  );
  const [simulateOutage, setSimulateOutage] = useState(false);
  const [simulateRateLimit, setSimulateRateLimit] = useState(false);

  const [triageLoading, setTriageLoading] = useState(false);
  const [triageData, setTriageData] = useState(null);
  const [errorMsg, setErrorMsg] = useState("");

  const [selectedCategory, setSelectedCategory] = useState("network");
  const [selectedPriority, setSelectedPriority] = useState("medium");
  const [replyDraft, setReplyDraft] = useState("");
  const [overrideReason, setOverrideReason] = useState("");

  const [tickets, setTickets] = useState([]);
  const [logs, setLogs] = useState([]);
  const [chatInput, setChatInput] = useState("How should we triage a repeated VPN drop?");
  const { messages, isStreaming, sendMessage } = useChatStream();

  const refreshData = async () => {
    try {
      const [tRes, lRes] = await Promise.all([fetch("/api/tickets"), fetch("/api/logs")]);
      if (tRes.ok) setTickets(await tRes.json());
      if (lRes.ok) setLogs(await lRes.json());
    } catch {
      // Ignore initial background refresh errors
    }
  };

  useEffect(() => {
    refreshData();
    const params = new URLSearchParams(window.location.search);
    const demoMode = params.get("demo");
    if (demoMode === "1") {
      (async () => {
        await handleSuggest();
        setChatInput("");
        await sendMessage("How should we triage a repeated VPN drop?");
      })();
    } else if (demoMode === "fallback") {
      setSimulateOutage(true);
      setSimulateRateLimit(true);
      (async () => {
        setTriageLoading(true);
        try {
          const res = await fetch("/api/triage", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              title,
              description,
              simulate_unavailable: true,
              simulate_rate_limit_once: true
            })
          });
          if (res.ok) {
            const data = await res.json();
            setTriageData(data);
            setSelectedCategory(data.suggestion.category);
            setSelectedPriority(data.suggestion.priority);
            setReplyDraft(data.suggestion.suggested_reply);
            await refreshData();
          }
        } finally {
          setTriageLoading(false);
        }
      })();
    }
  }, []);

  const handleSuggest = async () => {
    setErrorMsg("");
    setTriageLoading(true);
    try {
      const res = await fetch("/api/triage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          description,
          simulate_unavailable: simulateOutage,
          simulate_rate_limit_once: simulateRateLimit
        })
      });
      if (!res.ok) throw new Error(`Triage failed (${res.status})`);
      const data = await res.json();
      setTriageData(data);
      setSelectedCategory(data.suggestion.category);
      setSelectedPriority(data.suggestion.priority);
      setReplyDraft(data.suggestion.suggested_reply);
      await refreshData();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setTriageLoading(false);
    }
  };

  const isOverridden =
    triageData &&
    (triageData.suggestion.category !== selectedCategory ||
      triageData.suggestion.priority !== selectedPriority);

  const handleSubmitTicket = async (e) => {
    e.preventDefault();
    setErrorMsg("");
    try {
      const res = await fetch("/api/tickets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          description,
          category: selectedCategory,
          priority: selectedPriority,
          reply_draft:
            replyDraft ||
            "Thank you for reaching out. Our support team has received your ticket.",
          ai_suggested_category: triageData ? triageData.suggestion.category : null,
          ai_suggested_priority: triageData ? triageData.suggestion.priority : null,
          ai_confidence: triageData ? triageData.suggestion.confidence : null,
          override_reason: isOverridden ? overrideReason || "Agent refined classification" : null
        })
      });
      if (!res.ok) throw new Error(`Ticket submit failed (${res.status})`);
      await refreshData();
    } catch (err) {
      setErrorMsg(err.message);
    }
  };

  const handleChatSubmit = async (e) => {
    e.preventDefault();
    if (!chatInput.trim()) return;
    const msg = chatInput;
    setChatInput("");
    await sendMessage(msg);
  };

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <span className="badge">FS06 • Day 14</span>
          <h1>AI Support Triage &amp; Streaming Workbench</h1>
        </div>
        <div className="pill-group">
          <span className="pill">PII Masking Active</span>
          <span className="pill">Pydantic v2 Schema</span>
          <span className="pill">SSE /chat Streaming</span>
        </div>
      </header>

      {errorMsg && <div className="alert" role="alert">{errorMsg}</div>}

      <main className="grid">
        <section className="card">
          <h2>1. Support Ticket Form &amp; AI Suggest</h2>
          <form onSubmit={handleSubmitTicket}>
            <label htmlFor="ticket-title">Ticket Title</label>
            <input
              id="ticket-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />

            <label htmlFor="ticket-desc">Description (emails/phones masked automatically)</label>
            <textarea
              id="ticket-desc"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              required
            />

            <div className="checks">
              <label className="check-item">
                <input
                  type="checkbox"
                  checked={simulateRateLimit}
                  onChange={(e) => setSimulateRateLimit(e.target.checked)}
                />
                Simulate 429 retry
              </label>
              <label className="check-item">
                <input
                  type="checkbox"
                  checked={simulateOutage}
                  onChange={(e) => setSimulateOutage(e.target.checked)}
                />
                Simulate LLM outage (manual_triage fallback)
              </label>
            </div>

            <div className="btn-row">
              <button
                type="button"
                className="btn-ai"
                onClick={handleSuggest}
                disabled={triageLoading}
              >
                {triageLoading ? "Running AI Triage..." : "AI Suggest Category & Priority"}
              </button>
            </div>

            {triageData && (
              <div className={`suggestion-box ${triageData.suggestion.fallback_used ? "fallback" : ""}`}>
                <div className="suggestion-head">
                  <strong>
                    {triageData.suggestion.fallback_used
                      ? "Fallback Active: manual_triage"
                      : `AI Suggestion (v${triageData.suggestion.prompt_version})`}
                  </strong>
                  <span>
                    Confidence: {(triageData.suggestion.confidence * 100).toFixed(0)}% •{" "}
                    {triageData.usage.latency_ms} ms • {triageData.usage.total_tokens} tokens •{" "}
                    Retries: {triageData.usage.retries}
                  </span>
                </div>
                <p className="muted">Masked sent to LLM: {triageData.masked_preview}</p>
                <p className="muted">
                  Redacted: {triageData.pii_redacted.emails_redacted} email(s),{" "}
                  {triageData.pii_redacted.phones_redacted} phone(s)
                </p>
              </div>
            )}

            <div className="two-col">
              <div>
                <label htmlFor="category-select">Final Category (Accept or Override)</label>
                <select
                  id="category-select"
                  value={selectedCategory}
                  onChange={(e) => setSelectedCategory(e.target.value)}
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="priority-select">Final Priority (Accept or Override)</label>
                <select
                  id="priority-select"
                  value={selectedPriority}
                  onChange={(e) => setSelectedPriority(e.target.value)}
                >
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>{p}</option>
                  ))}
                </select>
              </div>
            </div>

            <label htmlFor="reply-draft">Suggested Reply Draft</label>
            <textarea
              id="reply-draft"
              rows={3}
              value={replyDraft}
              onChange={(e) => setReplyDraft(e.target.value)}
              placeholder="Click AI Suggest or draft a manual reply..."
            />

            {isOverridden && (
              <div>
                <label htmlFor="override-reason">Human Override Reason</label>
                <input
                  id="override-reason"
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="Why did you adjust the AI suggestion?"
                />
              </div>
            )}

            <div className="btn-row">
              <button type="submit" className="btn-primary">
                {isOverridden ? "Submit with Human Override" : "Accept & Submit Ticket"}
              </button>
            </div>
          </form>
        </section>

        <section className="card">
          <h2>2. Streaming AI Assistant (/chat SSE)</h2>
          <div className="chat-log" aria-live="polite">
            {messages.map((m) => (
              <div key={m.id} className={`chat-bubble ${m.role}`}>
                <span className="role-tag">{m.role === "user" ? "Agent" : "AI Stream"}</span>
                <p>{m.text || "..."}</p>
              </div>
            ))}
          </div>
          <form onSubmit={handleChatSubmit} className="chat-form">
            <label htmlFor="chat-input" className="sr-only">Ask AI assistant</label>
            <input
              id="chat-input"
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder="Ask triage assistant (SSE streaming)..."
            />
            <button type="submit" className="btn-ai" disabled={isStreaming}>
              {isStreaming ? "Streaming..." : "Send"}
            </button>
          </form>

          <h3 className="subhead">Submitted Tickets ({tickets.length})</h3>
          <div className="list-scroll">
            {tickets.map((t) => (
              <div key={t.id} className="ticket-item">
                <strong>#{t.id} {t.title_masked}</strong>
                <span>
                  {t.category} • {t.priority} •{" "}
                  {t.human_overridden ? `Overridden (AI: ${t.ai_suggested_category})` : "Accepted"}
                </span>
              </div>
            ))}
            {tickets.length === 0 && <p className="muted">No tickets submitted yet.</p>}
          </div>
        </section>
      </main>

      <section className="card telemetry">
        <h2>3. PII-Free Observability &amp; Override Log</h2>
        <table>
          <thead>
            <tr>
              <th>Event</th>
              <th>Provider / Model</th>
              <th>Tokens (In/Out)</th>
              <th>Latency</th>
              <th>Retries</th>
              <th>AI → Final</th>
              <th>PII Masked</th>
            </tr>
          </thead>
          <tbody>
            {logs.slice(0, 8).map((row, idx) => (
              <tr key={idx}>
                <td>{row.event}</td>
                <td>{row.provider} / {row.model}</td>
                <td>{row.input_tokens} / {row.output_tokens}</td>
                <td>{row.latency_ms} ms</td>
                <td>{row.retries}</td>
                <td>{row.ai_category || "-"} → {row.final_category || (row.overridden ? "override" : "suggested")}</td>
                <td>{row.pii_redacted_count}</td>
              </tr>
            ))}
            {logs.length === 0 && (
              <tr>
                <td colSpan={7} className="muted">Run AI Suggest or submit a ticket to record telemetry.</td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
