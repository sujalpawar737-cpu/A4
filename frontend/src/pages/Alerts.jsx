import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import {
  Badge, BAND_LABEL, Empty, ErrorBox, Loading, Modal, Note, ago, dateTime, inr, mins, pct, useFetch,
} from "../ui.jsx";

export default function Alerts() {
  const [tab, setTab] = useState("alerts");
  const alerts = useFetch(() => api.alerts(), []);
  const orders = useFetch(() => api.workOrders(), []);
  const decisions = useFetch(api.decisions, []);
  const policy = useFetch(api.policy, []);
  const [busy, setBusy] = useState(false);
  const [modal, setModal] = useState(null);
  const [err, setErr] = useState(null);

  const open = (alerts.data ?? []).filter((a) => a.state === "open");
  const ack = (alerts.data ?? []).filter((a) => a.state === "acknowledged");

  async function refresh() {
    setBusy(true); setErr(null);
    try { await api.refreshAlerts(); alerts.refetch(); orders.refetch(); }
    catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  }

  async function acknowledge(a) {
    setBusy(true);
    try { await api.ackAlert(a.id, "S. Pawar", "Reviewed on the floor"); alerts.refetch(); decisions.refetch(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  }

  return (
    <div className="content">
      <div className="row between wrap" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">Action</div>
          <h1 style={{ marginTop: 4 }}>Alerts, work and decisions</h1>
          <div className="muted small" style={{ marginTop: 4, maxWidth: 700 }}>
            An alert is a <i>request for a human to look</i>, not a diagnosis. Each one carries the
            evidence that produced it, and every action taken is written to an append-only log.
          </div>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn" onClick={refresh} disabled={busy}>{busy ? "Checking…" : "Run condition check"}</button>
        </div>
      </div>

      {err && <Note kind="danger">{err}</Note>}

      <div className="grid g4">
        <Summary label="Open alerts" value={open.length} tone={open.length ? "var(--amber)" : "var(--green)"} sub="awaiting review" />
        <Summary label="Acknowledged" value={ack.length} sub="with someone now" />
        <Summary label="Open work orders" value={(orders.data ?? []).filter((w) => w.status !== "closed").length} sub="on the maintenance queue" />
        <Summary label="Decisions logged" value={(decisions.data ?? []).length} sub="append-only audit trail" />
      </div>

      <div className="pill-tabs" style={{ width: "fit-content" }}>
        {[["alerts", `Alerts (${(alerts.data ?? []).length})`], ["work", `Work orders (${(orders.data ?? []).length})`],
          ["loop", "Automation & feedback"], ["log", "Decision log"]].map(([k, l]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>

      {tab === "alerts" && (
        alerts.loading ? <Loading label="Loading alerts" /> : alerts.error ? <ErrorBox error={alerts.error} onRetry={alerts.refetch} /> : (
          <div className="grid g2">
            {(alerts.data ?? []).length === 0 && <Empty>No alerts have been raised. That is the healthy state — the policy only fires on a sustained condition.</Empty>}
            {(alerts.data ?? []).map((a) => (
              <div className="card" key={a.id}>
                <div className="row between" style={{ alignItems: "flex-start" }}>
                  <div>
                    <div className="row" style={{ gap: 7 }}>
                      <Badge band={a.band}>{BAND_LABEL[a.band]}</Badge>
                      <Link to={`/assets/${a.asset_code}`} className="mono strong" style={{ color: "var(--text)" }}>{a.asset_code}</Link>
                      <span className="badge neutral">{a.state}</span>
                      {a.source === "backtest" && <span className="badge violet" title="Reconstructed from recorded faults">backtest</span>}
                    </div>
                    <div className="small" style={{ marginTop: 7, color: "var(--text-2)", maxWidth: 420 }}>
                      {a.reason}
                    </div>
                  </div>
                  <div style={{ textAlign: "right", flex: "none" }}>
                    <div className="mono" style={{ fontSize: "1.2rem" }}>{pct(a.risk, 0)}</div>
                    <div className="tiny faint">{a.horizon_hours} h risk</div>
                  </div>
                </div>

                <div className="hr-soft" />
                <div className="row between wrap" style={{ gap: 8 }}>
                  <span className="tiny faint mono">raised {ago(a.created_at)} · {a.model_version?.slice(0, 26)}</span>
                  <div className="row" style={{ gap: 6 }}>
                    {a.state === "open" && (
                      <button className="btn sm" onClick={() => acknowledge(a)} disabled={busy}>Acknowledge</button>
                    )}
                    {a.state !== "closed" && (
                      <button className="btn sm danger" onClick={() => setModal({ kind: "close", alert: a })}>Close with reason</button>
                    )}
                    <button className="btn sm ghost" onClick={() => setModal({ kind: "evidence", alert: a })}>Evidence</button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )
      )}

      {tab === "work" && (
        orders.loading ? <Loading label="Loading work orders" /> : (
          <div className="card flush">
            <div className="row between" style={{ padding: "13px 16px" }}>
              <div><div className="card-title">Maintenance queue</div>
                <div className="card-sub">Closing an order asks what was actually found — that is the feedback loop.</div></div>
              <button className="btn sm" onClick={() => setModal({ kind: "new" })}>New work order</button>
            </div>
            <div className="scroll-x">
              <table>
                <thead><tr><th>Status</th><th>Priority</th><th>Asset</th><th>Task</th><th>Owner</th><th>Due</th><th>Created</th><th /></tr></thead>
                <tbody>
                  {(orders.data ?? []).map((w) => (
                    <tr key={w.id}>
                      <td><span className={`badge ${w.status === "closed" ? "healthy" : "watch"}`}>{w.status}</span></td>
                      <td><Badge band={w.priority === "critical" ? "critical" : w.priority === "high" ? "high" : "watch"}>{w.priority}</Badge></td>
                      <td><Link to={`/assets/${w.asset_code}`} className="mono">{w.asset_code}</Link></td>
                      <td>
                        <div className="small">{w.title}</div>
                        {w.outcome && <div className="tiny" style={{ color: "var(--green)" }}>found: {w.outcome}</div>}
                      </td>
                      <td className="tiny muted">{w.owner}</td>
                      <td className="tiny mono">{w.due_at}</td>
                      <td className="tiny faint">{ago(w.created_at)}</td>
                      <td>
                        {w.status !== "closed" && (
                          <button className="btn sm" onClick={() => setModal({ kind: "closeWO", wo: w })}>Close</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(orders.data ?? []).length === 0 && <div style={{ padding: 18 }}><Empty>No work orders yet.</Empty></div>}
          </div>
        )
      )}

      {tab === "loop" && (
        <div className="grid g2">
          <div className="card">
            <div className="card-head"><div><div className="card-title">Automation rules — running now</div>
              <div className="card-sub">A background job re-evaluates every asset every 15 minutes</div></div></div>
            {policy.loading && <Loading label="Reading policy" />}
            <div className="col" style={{ gap: 11 }}>
              {(policy.data?.rules ?? []).map((r) => (
                <div key={r.id} className="row" style={{ gap: 10, alignItems: "flex-start" }}>
                  <span className="badge violet" style={{ marginTop: 1, flex: "none" }}>{String(r.value)}</span>
                  <div>
                    <div className="small strong">{r.rule}</div>
                    <div className="tiny faint" style={{ lineHeight: 1.45 }}>{r.why}</div>
                  </div>
                </div>
              ))}
            </div>
            <div className="hr-soft" />
            <Note>
              This is the part most dashboards never build: the twin does not wait for someone
              to open a page. It re-evaluates condition on a schedule, applies the rules above,
              and writes work into the queue. The same function is exposed as{" "}
              <span className="mono">Run condition check</span> so you can trigger it on demand
              and see exactly what it did.
            </Note>
          </div>

          <div className="col">
            <div className="card">
              <div className="card-head"><div><div className="card-title">Backtest on real recorded faults</div>
                <div className="card-sub">The only honest way to show the loop works before a pilot</div></div></div>
              <div className="row" style={{ gap: 18, alignItems: "flex-end", marginBottom: 4 }}>
                <div>
                  <div className="tiny faint">Alerts that preceded a recorded stop</div>
                  <div className="kpi-value" style={{ color: "var(--blue-2)" }}>
                    {policy.data?.backtest?.hit_count ?? 0}<span style={{ fontSize: "1rem", color: "var(--text-3)" }}>
                      /{policy.data?.backtest?.count ?? 0}</span>
                  </div>
                </div>
                <span className="badge violet" style={{ marginBottom: 8 }}>Backtest — replay, not a decision</span>
              </div>
              <Note kind="info">{policy.data?.backtest?.note ?? "No recorded faults inside the backtest window."}</Note>

              <div className="hr-soft" />
              <div className="eyebrow" style={{ marginBottom: 6 }}>Live loop — alerts a human closed</div>
              <div className="row" style={{ gap: 18, alignItems: "flex-end", marginBottom: 8 }}>
                <div>
                  <div className="tiny faint">Hit rate</div>
                  <div className="kpi-value" style={{ color: "var(--green)", fontSize: "1.4rem" }}>
                    {policy.data?.hit_rate == null ? "—" : pct(policy.data.hit_rate, 0)}
                  </div>
                </div>
                <div>
                  <div className="tiny faint">Sample</div>
                  <div className="mono" style={{ fontSize: "1.05rem" }}>
                    {policy.data?.verified_count ?? 0}/{policy.data?.closed_count ?? 0} closed
                  </div>
                </div>
              </div>
              <Note kind="info">{policy.data?.note ?? "Close an alert with a reason to start measuring."}</Note>
              <div className="col" style={{ gap: 6 }}>
                {(policy.data?.closed_alerts ?? []).slice().reverse().slice(0, 6).map((a) => (
                  <div key={a.id} className="row between">
                    <div className="row" style={{ gap: 7 }}>
                      <span style={{ color: a.verified ? "var(--green)" : "var(--text-3)" }}>{a.verified ? "✓" : "·"}</span>
                      <span className="mono tiny">{a.asset_code}</span>
                      <span className="tiny faint" style={{ maxWidth: 210, overflow: "hidden",
                        textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{a.closed_reason}</span>
                    </div>
                    <span className="tiny faint">{a.verified ? `${a.verified.lead_hours} h lead` : "no fault followed"}</span>
                  </div>
                ))}
                {(policy.data?.closed_alerts ?? []).length === 0 && (
                  <div className="tiny faint">
                    No live alert has been closed yet. Close one from the Alerts tab and this
                    counter starts measuring your own plant instead of the replay.
                  </div>
                )}
              </div>
            </div>
            <div className="card pad-sm">
              <div className="tiny faint" style={{ lineHeight: 1.55 }}>
                <b className="strong">Why this matters more than accuracy.</b> A model can report a
                good ROC-AUC and still be useless if nobody acts on it. This panel answers the
                only question a plant manager cares about: when we responded to an alert, was
                something actually wrong? The count is printed so a small sample cannot be
                mistaken for proof.
              </div>
            </div>
          </div>
        </div>
      )}

      {tab === "log" && (
        decisions.loading ? <Loading label="Loading the decision log" /> : (
          <div className="card">
            <div className="card-head"><div><div className="card-title">Decision log</div>
              <div className="card-sub">Who did what, when, and on what evidence. Rows are never edited.</div></div></div>
            <div className="scroll-x">
              <table>
                <thead><tr><th>When</th><th>Actor</th><th>Entity</th><th>Action</th><th>Rationale</th></tr></thead>
                <tbody>
                  {(decisions.data ?? []).map((d) => (
                    <tr key={d.id}>
                      <td className="tiny mono faint">{dateTime(d.created_at)}</td>
                      <td className="tiny">{d.actor}</td>
                      <td className="tiny mono">{d.entity} #{d.entity_id}</td>
                      <td><span className="badge neutral">{d.action}</span></td>
                      <td className="tiny muted" style={{ maxWidth: 380 }}>{d.rationale || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      )}

      {modal?.kind === "evidence" && (
        <Modal title={`Evidence — ${modal.alert.asset_code}`} onClose={() => setModal(null)}>
          <div className="col" style={{ gap: 10 }}>
            {(modal.alert.evidence ?? []).map((e, i) => (
              <div key={i} className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                <span className="badge neutral" style={{ fontSize: ".62rem" }}>{e.kind}</span>
                <div className="small" style={{ marginTop: 4, color: "var(--text-2)" }}>{e.text}</div>
              </div>
            ))}
            <div className="kv" style={{ marginTop: 4 }}>
              <dt>Risk at creation</dt><dd>{pct(modal.alert.risk, 1)}</dd>
              <dt>Raised</dt><dd>{dateTime(modal.alert.created_at)}</dd>
              <dt>Model</dt><dd style={{ fontSize: ".72rem" }}>{modal.alert.model_version}</dd>
            </div>
          </div>
        </Modal>
      )}

      {modal?.kind === "close" && (
        <CloseAlert alert={modal.alert} onClose={() => setModal(null)}
          onDone={() => { alerts.refetch(); decisions.refetch(); setModal(null); }} />
      )}

      {modal?.kind === "closeWO" && (
        <CloseWO wo={modal.wo} onClose={() => setModal(null)}
          onDone={() => { orders.refetch(); decisions.refetch(); setModal(null); }} />
      )}

      {modal?.kind === "new" && <NewWO assets={alerts.data} onClose={() => setModal(null)}
        onDone={() => { orders.refetch(); setModal(null); }} />}
    </div>
  );
}

function Summary({ label, value, sub, tone }) {
  return (
    <div className="card pad-sm kpi">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value" style={tone ? { color: tone } : undefined}>{value}</div>
      <div className="kpi-foot">{sub}</div>
    </div>
  );
}

function CloseAlert({ alert, onClose, onDone }) {
  const [reason, setReason] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const QUICK = ["Inspected — wear confirmed, part replaced", "Inspected — nothing found, false alert",
    "Deferred to next planned shutdown", "Machine was in setup, not a real deviation"];
  async function go() {
    if (!reason.trim()) { setErr("A closing reason is required — it becomes the audit record."); return; }
    setBusy(true);
    try { await api.closeAlert(alert.id, "S. Pawar", reason); onDone(); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  return (
    <Modal title={`Close alert — ${alert.asset_code}`} onClose={onClose}
      footer={<><button className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn primary" onClick={go} disabled={busy}>{busy ? "Saving…" : "Close alert"}</button></>}>
      <div className="col" style={{ gap: 10 }}>
        <Note kind="warn">
          Closing without a reason is how alert systems quietly become ignored. The reason you
          type here is what lets the plant later measure whether the model was right.
        </Note>
        <label className="field"><span>What did you find?</span>
          <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Bearing play measured 0.04 mm, replaced" />
        </label>
        <div className="row wrap" style={{ gap: 6 }}>
          {QUICK.map((q) => <button key={q} className="btn sm ghost" onClick={() => setReason(q)}>{q}</button>)}
        </div>
        {err && <Note kind="danger">{err}</Note>}
      </div>
    </Modal>
  );
}

function CloseWO({ wo, onClose, onDone }) {
  const [outcome, setOutcome] = useState("");
  const [avoided, setAvoided] = useState(0);
  const [err, setErr] = useState(null);
  async function go() {
    if (!outcome.trim()) { setErr("Record what was found."); return; }
    try { await api.closeWO(wo.id, { actor: "Technician", outcome, downtime_avoided_min: Number(avoided) || 0 }); onDone(); }
    catch (e) { setErr(e.message); }
  }
  return (
    <Modal title={`Close work order #${wo.id}`} onClose={onClose}
      footer={<><button className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn primary" onClick={go}>Close order</button></>}>
      <div className="col" style={{ gap: 10 }}>
        <label className="field"><span>What was actually found?</span>
          <textarea rows={3} value={outcome} onChange={(e) => setOutcome(e.target.value)} /></label>
        <label className="field"><span>Downtime avoided (minutes, your estimate)</span>
          <input type="number" value={avoided} onChange={(e) => setAvoided(e.target.value)} /></label>
        <Note kind="info">
          This closes the loop. Later the twin can compare predicted risk against what was found —
          that comparison is the honest measure of whether it is helping.
        </Note>
        {err && <Note kind="danger">{err}</Note>}
      </div>
    </Modal>
  );
}

function NewWO({ onClose, onDone }) {
  const [code, setCode] = useState("CNC-01");
  const [title, setTitle] = useState("Scheduled inspection");
  const [priority, setPriority] = useState("medium");
  const [err, setErr] = useState(null);
  async function go() {
    try {
      await api.createWO({ asset_code: code, title, priority, detail: "Created manually from the work queue.",
        kind: "inspection", due_days: 3 });
      onDone();
    } catch (e) { setErr(e.message); }
  }
  return (
    <Modal title="New work order" onClose={onClose}
      footer={<><button className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn primary" onClick={go}>Create</button></>}>
      <div className="col" style={{ gap: 10 }}>
        <label className="field"><span>Asset code</span><input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} /></label>
        <label className="field"><span>Title</span><input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label className="field"><span>Priority</span>
          <select value={priority} onChange={(e) => setPriority(e.target.value)}>
            {["critical", "high", "medium", "low"].map((p) => <option key={p}>{p}</option>)}
          </select></label>
        {err && <Note kind="danger">{err}</Note>}
      </div>
    </Modal>
  );
}
