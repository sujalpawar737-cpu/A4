import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Badge, ErrorBox, Hint, Loading, Meter, Note, num, pct, useFetch } from "../ui.jsx";

const pretty = (f) =>
  f.replace(/_/g, " ").replace(/\bz\b/, "deviation").replace(/\broll\b/, "rolling avg")
    .replace(/\bval\b/, "reading").replace(/\bstd\b/, "spread").replace(/\bdrift\b/, "change");

export default function Models() {
  const { data, loading, error, refetch } = useFetch(api.models, []);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  async function retrain() {
    setBusy(true); setMsg(null);
    try { const r = await api.retrain(); setMsg({ kind: "ok", text: "Retrained. Metrics below are the new run." }); refetch(); }
    catch (e) { setMsg({ kind: "danger", text: e.message }); }
    finally { setBusy(false); }
  }

  if (error) return <div className="content"><ErrorBox error={error} onRetry={refetch} /></div>;
  if (loading || !data) return <div className="content"><Loading label="Loading model cards" /></div>;

  const plant = data.live.find((m) => m.model && m.target);
  const ai4i = data.live.find((m) => m.dataset);

  return (
    <div className="content">
      <div className="row between wrap" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">Evidence</div>
          <h1 style={{ marginTop: 4 }}>Models</h1>
          <div className="muted small" style={{ marginTop: 4, maxWidth: 720 }}>
            Two model families, deliberately different, with the metrics that make each one
            uncomfortable — not just accuracy.
          </div>
        </div>
        <button className="btn" onClick={retrain} disabled={busy}>{busy ? "Training…" : "Retrain now"}</button>
      </div>
      {msg && <Note kind={msg.kind}>{msg.text}</Note>}

      {/* --------------------------------------------------- plant risk model */}
      {plant && (
        <div className="grid g-2-1">
          <div className="card">
            <div className="card-head">
              <div>
                <div className="row" style={{ gap: 8 }}>
                  <div className="card-title">Plant degradation risk</div>
                  <Badge tone="healthy">live</Badge>
                </div>
                <div className="card-sub">{plant.model} · target: {plant.target}</div>
              </div>
              <span className="badge neutral">trained on simulated plant records</span>
            </div>

            <div className="grid g4" style={{ marginBottom: 12 }}>
              <Metric label="ROC-AUC" value={pct(plant.roc_auc)} hint="How well the model ranks risky periods above safe ones. 0.5 is a coin flip; above 0.85 is strong for this kind of noisy operational data." />
              <Metric label="PR-AUC" value={pct(plant.pr_auc)} hint="The honest metric when failures are rare. A model can score 99% accuracy by always saying 'no failure' — PR-AUC punishes that." />
              <Metric label="Recall" value={pct(plant.recall)} hint="Of the periods that really did precede a breakdown, how many were flagged. Chosen to be high: a missed failure is expensive, a false alarm costs an inspection." />
              <Metric label="Precision" value={pct(plant.precision)} hint="Of the periods flagged, how many really preceded a breakdown. This is the number that determines whether technicians trust the system." />
            </div>

            <div className="scroll-x">
              <table>
                <thead><tr><th>Metric</th><th className="num">Value</th><th>What it means here</th></tr></thead>
                <tbody>
                  <tr><td>Training / test rows</td><td className="num">{num(plant.n_train)} / {num(plant.n_test)}</td><td className="tiny muted">Chronological split — no shuffling, so the future never leaks into the past.</td></tr>
                  <tr><td>Train / test base rate</td><td className="num">{pct(plant.base_rate_train)} / {pct(plant.base_rate_test)}</td><td className="tiny muted">Share of samples in a pre-failure window. Compare against precision: {pct(plant.precision)} vs {pct(plant.base_rate_test)} baseline.</td></tr>
                  <tr><td>Alert threshold</td><td className="num">{pct(plant.alert_threshold)}</td><td className="tiny muted">Chosen on a validation slice, never on the test set.</td></tr>
                  <tr><td>Brier score</td><td className="num">{plant.brier}</td><td className="tiny muted">Calibration error of the probabilities. Lower is better.</td></tr>
                  <tr><td>Alerts per asset-week</td><td className="num">{plant.alerts_per_asset_week}</td><td className="tiny muted">After the 2-sample + 24 h cooldown policy. Raw model output would be {plant.alerts_per_asset_week_raw}/week — unusable on a shop floor.</td></tr>
                  <tr><td>Faults in test window</td><td className="num">{plant.faults_with_warning}/{plant.faults_in_test}</td><td className="tiny muted">How many real breakdowns had at least one alert before they happened.</td></tr>
                  <tr><td>Median warning</td><td className="num">{plant.median_lead_hours} h</td><td className="tiny muted">Typical time between the first alert and the actual stop — the useful window for planning.</td></tr>
                </tbody>
              </table>
            </div>
            <div className="hr-soft" />
            <Note kind="warn">
              <b>What this does not say.</b> It estimates the probability of a recorded stop within
              48 hours. It does not identify a failed component, and it is calibrated on simulated
              plant records, not on a real customer&apos;s floor. A pilot would re-train it on that
              factory&apos;s own register before anyone relied on it.
            </Note>
          </div>

          <div className="col">
            <div className="card">
              <div className="card-head"><div><div className="card-title">What drives the risk</div>
                <div className="card-sub">Permutation importance on the held-out period</div></div></div>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart layout="vertical" data={(plant.top_features ?? []).slice(0, 9).map((f) => ({ ...f, label: pretty(f.feature) }))}
                  margin={{ left: 8, right: 10, top: 2, bottom: 2 }}>
                  <CartesianGrid stroke="#17223a" horizontal={false} />
                  <XAxis type="number" hide />
                  <YAxis type="category" dataKey="label" width={112} tickLine={false} axisLine={false}
                    tick={{ fontSize: 9.5 }} />
                  <Tooltip contentStyle={{ background: "#0a1120", border: "1px solid #1e2b44", borderRadius: 8, fontSize: ".75rem" }}
                    formatter={(v) => [v.toFixed(4), "importance"]} />
                  <Bar dataKey="importance" radius={[0, 3, 3, 0]}>
                    {(plant.top_features ?? []).slice(0, 9).map((_, i) => (
                      <Cell key={i} fill={i === 0 ? "#3b8ffb" : "#25507f"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
              <div className="tiny faint">
                Vibration and availability dominate — which matches how machinists actually diagnose
                a failing spindle. A model whose top features contradict floor experience should not
                be trusted even if its score is high.
              </div>
            </div>
            <div className="card pad-sm">
              <div className="eyebrow" style={{ marginBottom: 6 }}>Model registry</div>
              <div className="col" style={{ gap: 6 }}>
                {(data.registry ?? []).map((m) => (
                  <div key={m.id} className="row between">
                    <span className="mono tiny">{m.id}</span>
                    <span className="tiny faint">{m.dataset}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* --------------------------------------------------- AI4I benchmark */}
      {ai4i && <Benchmark data={ai4i} />}
    </div>
  );
}

function Metric({ label, value, hint }) {
  return (
    <div>
      <div className="tiny faint">{label} {hint && <Hint text={hint} />}</div>
      <div className="mono" style={{ fontSize: "1.24rem", marginTop: 2 }}>{value}</div>
    </div>
  );
}

function Benchmark({ data }) {
  const [form, setForm] = useState({ type: "M", air_temp: 298.1, process_temp: 308.6, rpm: 1551, torque: 42.8, tool_wear: 0 });
  const [out, setOut] = useState(null);
  const [busy, setBusy] = useState(false);
  const rf = data.models.random_forest;
  const lr = data.models.logistic_regression;

  async function predict() {
    setBusy(true);
    try { setOut(await api.benchmarkPredict({
      type: form.type, air_temp: +form.air_temp, process_temp: +form.process_temp,
      rpm: +form.rpm, torque: +form.torque, tool_wear: +form.tool_wear,
    })); } catch (e) { setOut({ error: e.message }); } finally { setBusy(false); }
  }

  return (
    <div className="card">
      <div className="card-head">
        <div>
          <div className="row" style={{ gap: 8 }}>
            <div className="card-title">AI4I 2020 failure benchmark</div>
            <Badge tone="violet">real public dataset</Badge>
          </div>
          <div className="card-sub">{data.dataset} · {num(data.rows)} rows · {data.imbalance.failures} failures ({data.imbalance.failure_rate_pct}% of rows)</div>
        </div>
        <span className="badge neutral">not plant evidence</span>
      </div>

      <div className="grid g-2-1">
        <div>
          <div className="scroll-x">
            <table>
              <thead><tr><th>Model</th><th className="num">Accuracy</th><th className="num">Precision</th><th className="num">Recall</th><th className="num">F1</th><th className="num">ROC-AUC</th><th className="num">PR-AUC</th></tr></thead>
              <tbody>
                {[["Random forest", rf], ["Logistic regression", lr]].map(([n, m]) => (
                  <tr key={n}>
                    <td>{n}</td>
                    <td className="num">{pct(m.accuracy)}</td>
                    <td className="num">{pct(m.precision)}</td>
                    <td className="num">{pct(m.recall)}</td>
                    <td className="num">{pct(m.f1)}</td>
                    <td className="num">{pct(m.roc_auc)}</td>
                    <td className="num">{pct(m.pr_auc)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row wrap" style={{ gap: 6, margin: "10px 0" }}>
            {Object.entries(data.imbalance.by_mode).map(([k, v]) => (
              <span key={k} className="badge neutral" style={{ fontSize: ".66rem" }}>{k}: {v}</span>
            ))}
          </div>
          <Note kind="warn">
            Accuracy is 99% and that number is almost meaningless: only{" "}
            {data.imbalance.failure_rate_pct}% of rows are failures. The logistic regression line
            shows why the comparison matters. This dataset is generated from physics rules, so its
            scores describe the rules, not a real line.
          </Note>

          <div className="hr-soft" />
          <div className="eyebrow" style={{ marginBottom: 8 }}>Try one row — the model, plus the physics that explains it</div>
          <div className="grid g3" style={{ gap: 9 }}>
            <label className="field"><span>Type</span>
              <select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
                <option value="L">L — low grade</option><option value="M">M — medium</option><option value="H">H — high</option>
              </select></label>
            <label className="field"><span>Air temp (K)</span><input type="number" step="0.1" value={form.air_temp} onChange={(e) => setForm({ ...form, air_temp: e.target.value })} /></label>
            <label className="field"><span>Process temp (K)</span><input type="number" step="0.1" value={form.process_temp} onChange={(e) => setForm({ ...form, process_temp: e.target.value })} /></label>
            <label className="field"><span>Speed (rpm)</span><input type="number" value={form.rpm} onChange={(e) => setForm({ ...form, rpm: e.target.value })} /></label>
            <label className="field"><span>Torque (Nm)</span><input type="number" step="0.1" value={form.torque} onChange={(e) => setForm({ ...form, torque: e.target.value })} /></label>
            <label className="field"><span>Tool wear (min)</span><input type="number" value={form.tool_wear} onChange={(e) => setForm({ ...form, tool_wear: e.target.value })} /></label>
          </div>
          <button className="btn primary" style={{ marginTop: 10 }} onClick={predict} disabled={busy}>
            {busy ? "Scoring…" : "Score this row"}
          </button>
          <div className="row wrap" style={{ gap: 6, marginTop: 8 }}>
            {[["Healthy", { type: "M", air_temp: 298.1, process_temp: 308.6, rpm: 1551, torque: 42.8, tool_wear: 0 }],
              ["Heat dissipation", { type: "L", air_temp: 303.5, process_temp: 309.0, rpm: 1300, torque: 60, tool_wear: 180 }],
              ["Overstrain", { type: "H", air_temp: 298, process_temp: 308, rpm: 1100, torque: 70, tool_wear: 210 }]].map(([l, v]) => (
                <button key={l} className="btn sm ghost" onClick={() => setForm(v)}>{l}</button>
              ))}
          </div>
        </div>

        <div>
          {!out && <div className="empty">Score a row to see the probability, the likely failure mode, and the reason.</div>}
          {out?.error && <Note kind="danger">{out.error}</Note>}
          {out && !out.error && (
            <div className="col" style={{ gap: 10 }}>
              <div className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                <div className="kpi-label">Failure probability</div>
                <div className="kpi-value sm" style={{ color: out.failure_probability > 0.5 ? "var(--red)" : "var(--green)" }}>
                  {pct(out.failure_probability)}
                </div>
                <Meter value={out.failure_probability} color={out.failure_probability > 0.5 ? "var(--red)" : "var(--green)"} height={4} />
                <div className="tiny faint" style={{ marginTop: 5 }}>{out.verdict}</div>
              </div>
              <div>
                <div className="tiny faint" style={{ marginBottom: 4 }}>Most likely mode</div>
                {out.top_modes.map((m) => (
                  <div key={m.mode} className="row between" style={{ marginBottom: 4 }}>
                    <span className="tiny">{m.mode}</span>
                    <span className="tiny mono">{pct(m.probability)}</span>
                  </div>
                ))}
              </div>
              {out.physics_notes.length > 0 && (
                <div className="col" style={{ gap: 6 }}>
                  <div className="tiny faint">Why</div>
                  {out.physics_notes.map((n, i) => <div key={i} className="tiny" style={{ color: "var(--amber)" }}>• {n}</div>)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
