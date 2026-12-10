import { api } from "../api.js";
import { Badge, ErrorBox, Loading, dateTime, useFetch } from "../ui.jsx";

/**
 * Shift handover brief.
 *
 * Deliberately a *document*, not a dashboard: a supervisor at 6 am has four minutes.
 * It prints cleanly (Cmd/Ctrl-P) so it can go into the shift book, and it stamps its
 * own generation time so nobody mistakes yesterday's brief for a live view.
 */
export default function ShiftBrief({ onClose }) {
  const { data, loading, error, refetch } = useFetch(api.brief, []);

  return (
    <div className="modal-back" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ width: "min(720px, 100%)" }}>
        <div className="row between" style={{ marginBottom: 12 }}>
          <div className="eyebrow">Shift handover brief</div>
          <div className="row" style={{ gap: 6 }}>
            <button className="btn sm" onClick={() => window.print()}>Print</button>
            <button className="btn sm ghost" onClick={onClose}>Close</button>
          </div>
        </div>

        {loading && <Loading label="Building the brief" />}
        {error && <ErrorBox error={error} onRetry={refetch} />}

        {data && (
          <div id="brief-print">
            <div style={{ borderBottom: "1px solid var(--line)", paddingBottom: 10, marginBottom: 14 }}>
              <h2>{data.plant}</h2>
              <div className="tiny faint" style={{ marginTop: 3 }}>
                Generated {dateTime(data.generated_at)} · record window {data.window} ·{" "}
                {data.provenance === "seeded_plant_simulator" ? "simulated plant records" : "imported records"}
              </div>
            </div>

            <div className="grid g3" style={{ marginBottom: 16 }}>
              {data.headline.map((h) => (
                <div key={h.label}>
                  <div className="tiny faint">{h.label}</div>
                  <div className="mono" style={{ fontSize: "1.35rem", marginTop: 1 }}>{h.value}</div>
                  <div className="tiny faint">{h.detail}</div>
                </div>
              ))}
            </div>

            <Section title="Watch these machines">
              {data.watch.length === 0 && <div className="tiny faint">No machine is showing an abnormal condition.</div>}
              {data.watch.map((w) => (
                <div key={w.asset} className="row between" style={{ padding: "5px 0", borderBottom: "1px solid var(--line-soft)" }}>
                  <div className="row" style={{ gap: 8 }}>
                    <span className="mono strong">{w.asset}</span>
                    <Badge band={w.band} />
                  </div>
                  <span className="tiny mono faint">{(w.risk * 100).toFixed(0)}% · 48 h</span>
                </div>
              ))}
            </Section>

            <Section title="Do these today">
              {data.must_do.length === 0 && <div className="tiny faint">The maintenance queue is clear.</div>}
              {data.must_do.map((m, i) => (
                <div key={i} className="row between" style={{ padding: "5px 0", borderBottom: "1px solid var(--line-soft)" }}>
                  <div>
                    <span className="mono small">{m.asset}</span>
                    <span className="small" style={{ marginLeft: 8 }}>{m.task}</span>
                  </div>
                  <span className="row" style={{ gap: 8 }}>
                    <Badge band={m.priority === "critical" ? "critical" : m.priority === "high" ? "high" : "watch"}>{m.priority}</Badge>
                    <span className="tiny mono faint">due {m.due}</span>
                  </span>
                </div>
              ))}
            </Section>

            <Section title="Where the week went">
              <div className="small">
                The largest single loss was <b>{data.biggest_loss.reason.replace(/_/g, " ")}</b> at{" "}
                <b>{data.biggest_loss.minutes} minutes</b>, roughly{" "}
                <b>₹{data.biggest_loss.cost_inr.toLocaleString("en-IN")}</b> at a mid-criticality rate.
                {data.open_alerts > 0
                  ? ` ${data.open_alerts} alert${data.open_alerts > 1 ? "s" : ""} still awaiting review.`
                  : " No alert is awaiting review."}
              </div>
            </Section>

            <div className="tiny faint" style={{ marginTop: 16, borderTop: "1px solid var(--line)", paddingTop: 8, lineHeight: 1.5 }}>
              {data.footnote}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div className="eyebrow" style={{ marginBottom: 5 }}>{title}</div>
      {children}
    </div>
  );
}
