import { api } from "../api.js";
import { ErrorBox, Loading, Note, num, pct, useFetch } from "../ui.jsx";

/**
 * The page an examiner, an auditor or a skeptical plant manager opens first.
 * It answers one question: "why should I believe any of this?"
 * Every claim here is computed from the database, not written as marketing copy.
 */
export default function Trust() {
  const { data, loading, error, refetch } = useFetch(api.trust, []);
  if (error) return <div className="content"><ErrorBox error={error} onRetry={refetch} /></div>;
  if (loading || !data) return <div className="content"><Loading label="Collecting provenance" /></div>;

  const m = data.model ?? {};

  return (
    <div className="content">
      <div>
        <div className="eyebrow">Evidence</div>
        <h1 style={{ marginTop: 4 }}>Trust, provenance and limits</h1>
        <div className="muted small" style={{ marginTop: 4, maxWidth: 780 }}>
          A dashboard is easy to fake. This page exists so that every number elsewhere in the
          product can be traced, and so the places where the system <i>does not know</i> are stated
          as plainly as the places where it does.
        </div>
      </div>

      <div className="grid g3">
        <div className="card pad-sm kpi">
          <div className="kpi-label">Record provenance</div>
          <div className="kpi-value sm" style={{ fontSize: "1rem", lineHeight: 1.35 }}>
            {data.provenance === "seeded_plant_simulator" ? "Documented plant simulator" : data.provenance}
          </div>
          <div className="kpi-foot" style={{ display: "block", lineHeight: 1.5 }}>{data.provenance_note}</div>
        </div>
        <div className="card pad-sm kpi">
          <div className="kpi-label">Record window</div>
          <div className="kpi-value sm" style={{ fontFamily: "var(--mono)" }}>{data.window[0]}<br />→ {data.window[1]}</div>
          <div className="kpi-foot">{num(data.counts.shifts)} shift rows · {num(data.counts.telemetry)} telemetry readings</div>
        </div>
        <div className="card pad-sm kpi">
          <div className="kpi-label">Benchmark dataset</div>
          <div className="kpi-value sm" style={{ fontSize: "1rem", lineHeight: 1.35 }}>UCI AI4I 2020</div>
          <div className="kpi-foot" style={{ display: "block", lineHeight: 1.5 }}>
            Real, public, and explicitly synthetic. Used only to show a supervised failure-mode
            workflow — never mixed into the plant&apos;s own numbers.
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-head"><div><div className="card-title">What the system checks about itself</div>
          <div className="card-sub">Each line is a property of the running code, not a claim in a slide</div></div></div>
        <div className="col" style={{ gap: 11 }}>
          {data.checks.map((c, i) => (
            <div key={i} className="row" style={{ gap: 11, alignItems: "flex-start" }}>
              <span style={{
                width: 20, height: 20, borderRadius: 6, display: "grid", placeItems: "center", flex: "none",
                background: "var(--green-dim)", color: "var(--green)", fontSize: 11, fontWeight: 800,
              }}>✓</span>
              <div>
                <div className="small strong">{c.check}</div>
                <div className="tiny faint" style={{ marginTop: 1 }}>{c.detail}</div>
              </div>
              <span className="badge healthy" style={{ marginLeft: "auto" }}>{c.status}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="grid g2">
        <div className="card">
          <div className="card-head"><div><div className="card-title">Measured performance, including the bad parts</div></div></div>
          <div className="kv">
            <dt>ROC-AUC</dt><dd>{pct(m.roc_auc)}</dd>
            <dt>PR-AUC (vs {pct(m.base_rate_test)} base rate)</dt><dd>{pct(m.pr_auc)}</dd>
            <dt>Recall at chosen threshold</dt><dd>{pct(m.recall)}</dd>
            <dt>Precision at chosen threshold</dt><dd>{pct(m.precision)}</dd>
            <dt>Alerts per asset-week (after policy)</dt><dd>{m.alerts_per_asset_week}</dd>
            <dt>Faults with prior warning</dt><dd>{m.faults_with_warning}/{m.faults_in_test}</dd>
            <dt>Median warning lead</dt><dd>{m.median_lead_hours} h</dd>
          </div>
          <div className="hr-soft" />
          <Note kind="warn">
            <b>Precision is {pct(m.precision)}.</b> That means roughly{" "}
            {Math.round((1 - m.precision) * 10)} in 10 alerts will not be followed by a breakdown in
            the next 48 hours. This is a deliberate trade: an inspection costs a fraction of an
            unplanned stop. It is stated here so nobody is surprised on the floor.
          </Note>
        </div>

        <div className="card">
          <div className="card-head"><div><div className="card-title">Known limitations</div>
            <div className="card-sub">Written down before anyone asks</div></div></div>
          <div className="col" style={{ gap: 9 }}>
            {[
              ["Records are simulated", "The plant register is produced by a seeded, causal simulator so the project is reproducible and the ground truth is known. It is not a customer's data. The Data Room importer replaces it in a pilot."],
              ["No component-level diagnosis", "The model estimates stop probability, not 'the bearing will fail'. The UI never names a failed part."],
              ["Expected values are not guarantees", "The repair-vs-run card is an expected value with its inputs printed. It assumes the risk is roughly constant over the window."],
              ["Simulator is calibrated to this plant", "Stop rates and durations come from this asset's own history. Pointing it at a different factory requires that factory's register first."],
              ["No automatic machine control", "AdaptTwin recommends; a human decides. There is no write path to any PLC or machine setting."],
            ].map(([t, d], i) => (
              <div key={i}>
                <div className="small strong">{t}</div>
                <div className="tiny faint" style={{ lineHeight: 1.5 }}>{d}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-head"><div><div className="card-title">Data inventory</div>
          <div className="card-sub">What is actually stored, and where each number on screen comes from</div></div></div>
        <div className="scroll-x">
          <table>
            <thead><tr><th>Table</th><th className="num">Rows</th><th>Source</th><th>Feeds</th><th>Mutability</th></tr></thead>
            <tbody>
              {[
                ["shifts", data.counts.shifts, "Plant register (simulated) or Data Room import", "OEE, availability, downtime cost, loss Pareto", "upsert on import"],
                ["telemetry", data.counts.telemetry, "Machine log samples / importer", "Condition, drift, risk model features", "append"],
                ["faults", data.counts.faults, "Recorded breakdowns", "Risk training label, repair cost history", "append"],
                ["interventions", data.counts.interventions, "PM and repair entries", "History, maintenance effect", "append"],
                ["alerts", data.counts.alerts, "Policy over live condition", "Work queue, decision support", "state changes only"],
                ["work_orders", data.counts.work_orders, "Alerts + manual creation", "Maintenance queue", "status changes only"],
                ["decisions", data.counts.decisions, "Every human action", "Audit trail", "append-only"],
                ["data_imports", data.counts.imports, "Data Room", "Provenance, checksum, audit report", "append-only"],
              ].map((r) => (
                <tr key={r[0]}>
                  <td className="mono small">{r[0]}</td>
                  <td className="num">{num(r[1])}</td>
                  <td className="tiny muted">{r[2]}</td>
                  <td className="tiny muted">{r[3]}</td>
                  <td className="tiny faint">{r[4]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <Note>
        <b>How to verify this in the room.</b> Open the Models page and press Retrain — it re-runs
        the training script from the raw CSVs and returns the same metrics. Open the Data Room,
        upload any of your own Excel sheets, and watch the audit reject or accept rows. Open an
        asset and check that OEE is the product of the three printed ratios. None of it depends on
        a stored screenshot.
      </Note>
    </div>
  );
}
