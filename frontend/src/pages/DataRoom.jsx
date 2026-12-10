import { useRef, useState } from "react";
import { api } from "../api.js";
import { Badge, ErrorBox, Loading, Modal, Note, dateTime, num, pct, useFetch } from "../ui.jsx";

export default function DataRoom() {
  const imports = useFetch(api.imports, []);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const fileRef = useRef(null);
  const [drag, setDrag] = useState(false);

  async function upload(file) {
    if (!file) return;
    setBusy(true); setErr(null); setReport(null);
    try {
      const r = await api.upload(file);
      setReport(r); imports.refetch();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }

  return (
    <div className="content">
      <div>
        <div className="eyebrow">Evidence</div>
        <h1 style={{ marginTop: 4 }}>Data room</h1>
        <div className="muted small" style={{ marginTop: 4, maxWidth: 760 }}>
          The premise of this project is that factory records are messy. So this room does not
          silently clean your file — it audits it, tells you exactly which rows are wrong, and
          then tells you what the file is and is <i>not</i> allowed to be used for.
        </div>
      </div>

      <div className="grid g-1-2">
        {/* ------------------------------------------------- drop zone */}
        <div className="col">
          <div className="card"
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files?.[0]); }}
            style={{
              borderStyle: "dashed", borderColor: drag ? "var(--blue)" : "var(--line)",
              background: drag ? "var(--blue-dim)" : undefined, textAlign: "center", padding: "26px 16px",
            }}>
            <div style={{ fontSize: "1.7rem", opacity: 0.4 }}>⇪</div>
            <div className="strong" style={{ marginTop: 8 }}>Drop a CSV or Excel file</div>
            <div className="tiny faint" style={{ marginTop: 4, lineHeight: 1.5 }}>
              Shift register, machine log, or a supervisor&apos;s note sheet.<br />
              Nothing is written to the twin until the audit passes.
            </div>
            <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls,.txt" hidden
              onChange={(e) => upload(e.target.files?.[0])} />
            <button className="btn primary" style={{ marginTop: 12 }} onClick={() => fileRef.current?.click()} disabled={busy}>
              {busy ? "Auditing…" : "Choose a file"}
            </button>
            <div className="hr-soft" style={{ margin: "14px 0 10px" }} />
            <div className="tiny faint" style={{ marginBottom: 6 }}>Need the exact format?</div>
            <div className="row" style={{ gap: 6, justifyContent: "center" }}>
              <a className="btn sm" href="/api/imports/template?kind=shift" download>Shift template</a>
              <a className="btn sm" href="/api/imports/template?kind=telemetry" download>Telemetry template</a>
            </div>
          </div>
          {err && <Note kind="danger">{err}</Note>}
          {busy && <Loading label="Reading, validating and scoring the file" />}
          {report && <AuditReport r={report} onClose={() => setReport(null)} />}
        </div>

        {/* ------------------------------------------------- note parser */}
        <NoteParser />
      </div>

      {/* ------------------------------------------------- import history */}
      <div className="card flush">
        <div className="row between" style={{ padding: "13px 16px" }}>
          <div><div className="card-title">Import history</div>
            <div className="card-sub">Every file, its checksum, and the verdict it received</div></div>
        </div>
        {imports.loading && <div style={{ padding: 16 }}><Loading /></div>}
        {imports.error && <div style={{ padding: 16 }}><ErrorBox error={imports.error} onRetry={imports.refetch} /></div>}
        <div className="scroll-x">
          <table>
            <thead><tr><th>File</th><th>Kind</th><th>Verdict</th><th className="num">Rows in</th><th className="num">Accepted</th><th className="num">Flagged</th><th>Checksum</th><th>When</th><th /></tr></thead>
            <tbody>
              {(imports.data ?? []).map((im) => (
                <tr key={im.id}>
                  <td className="small">{im.filename}</td>
                  <td><span className="badge neutral">{im.kind}</span></td>
                  <td><Badge tone={im.verdict === "accepted" ? "healthy" : im.verdict === "review" ? "high" : "critical"}>{im.verdict}</Badge></td>
                  <td className="num">{num(im.rows_in)}</td>
                  <td className="num">{num(im.rows_accepted)}</td>
                  <td className="num">{num(im.rows_flagged)}</td>
                  <td className="mono tiny faint">{im.checksum}</td>
                  <td className="tiny faint">{dateTime(im.created_at)}</td>
                  <td><button className="btn sm ghost" onClick={() => setReport({ ...im.report, filename: im.filename })}>Report</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {(imports.data ?? []).length === 0 && <div style={{ padding: 18 }}><div className="empty">No file has been imported yet. The twin is running on its seeded records.</div></div>}
      </div>
    </div>
  );
}

function AuditReport({ r, onClose }) {
  const g = r.gate ?? {};
  return (
    <div className="card">
      <div className="row between" style={{ alignItems: "flex-start" }}>
        <div>
          <div className="row" style={{ gap: 8 }}>
            <div className="card-title">{r.filename}</div>
            <Badge tone={r.verdict === "accepted" ? "healthy" : r.verdict === "review" ? "high" : "critical"}>{r.verdict}</Badge>
          </div>
          <div className="tiny faint" style={{ marginTop: 3 }}>
            {r.rows_accepted} of {r.rows_in} rows accepted · {r.flag_count ?? r.rows_flagged} flagged · detected as{" "}
            <span className="mono">{r.kind}</span>
          </div>
        </div>
        <button className="btn sm ghost" onClick={onClose}>Dismiss</button>
      </div>

      <Note kind={r.verdict === "accepted" ? "ok" : r.verdict === "review" ? "warn" : "danger"}>{r.summary}</Note>

      {r.errors?.length > 0 && (
        <div className="col" style={{ gap: 4, marginTop: 8 }}>
          {r.errors.map((e, i) => <div key={i} className="tiny" style={{ color: "var(--red)" }}>• {e}</div>)}
        </div>
      )}

      {g.why && (
        <>
          <div className="hr-soft" />
          <div className="eyebrow" style={{ marginBottom: 7 }}>What this file may be used for</div>
          <div className="grid g4" style={{ gap: 8 }}>
            {[["Report", g.can_report], ["Update dashboard", g.can_update_dashboard],
              ["Calibrate model", g.can_calibrate_model], ["Train new model", g.can_train_new_model]].map(([l, ok]) => (
                <div key={l} className="card pad-sm" style={{ background: "var(--panel-2)", padding: "8px 10px" }}>
                  <div className="row" style={{ gap: 6 }}>
                    <span style={{ color: ok ? "var(--green)" : "var(--text-3)", fontSize: 11 }}>{ok ? "✓" : "—"}</span>
                    <span className="tiny" style={{ color: ok ? "var(--text)" : "var(--text-3)" }}>{l}</span>
                  </div>
                </div>
              ))}
          </div>
          <div className="tiny faint" style={{ marginTop: 6 }}>
            Clean-row ratio: {pct(g.clean_ratio)}. {g.why}
          </div>
        </>
      )}

      {r.column_mapping?.length > 0 && (
        <>
          <div className="hr-soft" />
          <div className="eyebrow" style={{ marginBottom: 5 }}>Columns recognised</div>
          <div className="row wrap" style={{ gap: 5 }}>
            {r.column_mapping.map((m, i) => <span key={i} className="badge neutral" style={{ fontSize: ".65rem" }}>{m}</span>)}
          </div>
        </>
      )}

      {r.flags?.length > 0 && (
        <>
          <div className="hr-soft" />
          <div className="eyebrow" style={{ marginBottom: 5 }}>Flagged rows — nothing was silently dropped</div>
          <div className="scroll-x" style={{ maxHeight: 200, overflowY: "auto" }}>
            <table>
              <thead><tr><th className="num">Line</th><th>Field</th><th>Issue</th><th>Action taken</th></tr></thead>
              <tbody>
                {r.flags.map((f, i) => (
                  <tr key={i}>
                    <td className="num tiny">{f.row}</td>
                    <td className="tiny mono">{f.field}</td>
                    <td className="tiny">{f.issue}</td>
                    <td className="tiny faint">{f.action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function NoteParser() {
  const [text, setText] = useState("CNC-03 stopped at 2pm, spindle making noise, around 45 min down, technician called");
  const [parsed, setParsed] = useState(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState(null);

  async function parse() {
    setBusy(true); setErr(null); setSaved(false);
    try { setParsed(await api.parseNote(text)); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  async function confirm() {
    try {
      await api.confirmNote({
        asset_code: parsed.asset_code, reason: parsed.reason || "breakdown",
        minutes: parsed.minutes || 30, shift: "A",
      });
      setSaved(true);
    } catch (e) { setErr(e.message); }
  }

  return (
    <div className="card">
      <div className="card-head"><div>
        <div className="card-title">Supervisor note → structured record</div>
        <div className="card-sub">The way most MSME data actually arrives: a WhatsApp line at 9 pm</div>
      </div></div>
      <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row" style={{ gap: 8, marginTop: 8 }}>
        <button className="btn primary sm" onClick={parse} disabled={busy}>{busy ? "Reading…" : "Extract fields"}</button>
        <span className="tiny faint">Rule-based, so you can see exactly why it matched.</span>
      </div>

      {err && <Note kind="danger" style={{ marginTop: 8 }}>{err}</Note>}

      {parsed && (
        <div style={{ marginTop: 10 }}>
          <div className="kv">
            <dt>Asset</dt><dd>{parsed.asset_code ?? <span className="faint">not found</span>}</dd>
            <dt>Reason</dt><dd>{parsed.reason ?? <span className="faint">not found</span>}</dd>
            <dt>Duration</dt><dd>{parsed.minutes ? `${parsed.minutes} min` : <span className="faint">not found</span>}</dd>
            <dt>Confidence</dt><dd><Badge tone={parsed.confidence === "high" ? "healthy" : parsed.confidence === "medium" ? "high" : "critical"}>{parsed.confidence}</Badge></dd>
          </div>
          {parsed.matched_terms?.length > 0 && (
            <div className="row wrap" style={{ gap: 5, marginTop: 6 }}>
              <span className="tiny faint">matched:</span>
              {parsed.matched_terms.map((t) => <span key={t} className="badge neutral" style={{ fontSize: ".62rem" }}>{t}</span>)}
            </div>
          )}
          <Note kind="warn" style={{ marginTop: 8 }}>
            A parsed note is a <b>proposal</b>, never a fact. Confirm it to write a downtime top-up
            onto today&apos;s register row — and the audit log records that it came from a note, not
            from a machine reading.
          </Note>
          <div className="row" style={{ gap: 8, marginTop: 8 }}>
            <button className="btn sm" onClick={confirm} disabled={!parsed.asset_code || saved}>
              {saved ? "Written to register ✓" : "Confirm and apply"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
