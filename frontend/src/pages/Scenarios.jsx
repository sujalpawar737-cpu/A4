import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Badge, ErrorBox, Hint, Loading, Meter, Note, inr, mins, num, pct, useFetch } from "../ui.jsx";

/**
 * Scenario Lab.
 *
 * The point of this page is *decision hygiene*, not a pretty chart:
 *  - it always shows the baseline and the alternative side by side
 *  - it shows the spread (P10–P90), because a single number hides risk
 *  - it states every assumption the simulation used
 *  - when the alternative is genuinely worse, it says so instead of selling it
 */
export default function Scenarios() {
  const assets = useFetch(api.assets, []);
  const [code, setCode] = useState("CNC-01");
  const [demand, setDemand] = useState(200);
  const [pmStart, setPmStart] = useState(180);
  const [pmDur, setPmDur] = useState(45);
  const [heads, setHeads] = useState(1);
  const [forced, setForced] = useState(false);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const saved = useFetch(api.scenarios, []);

  const asset = (assets.data ?? []).find((a) => a.code === code);

  async function run(save = false) {
    setBusy(true); setErr(null);
    try {
      const r = await api.simulate({
        asset_code: code, demand_units: Number(demand), heads: Number(heads),
        planned_stops: pmDur > 0 ? [{ start_min: Number(pmStart), duration_min: Number(pmDur), reason: "planned_pm" }] : [],
        forced_run: forced,
        save, name: save ? `${code} · ${forced ? "forced run" : `${pmDur} min PM`}` : undefined,
      });
      setResult(r);
      if (save) saved.refetch();
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }

  const histData = useMemo(() => {
    if (!result) return [];
    const b = result.baseline.histogram, a = result.scenario.histogram;
    const max = Math.max(b.length, a.length);
    return Array.from({ length: max }, (_, i) => ({
      label: b[i] ? `${b[i].from}` : "", baseline: b[i]?.count ?? 0, scenario: a[i]?.count ?? 0,
    }));
  }, [result]);

  return (
    <div className="content">
      <div className="row between wrap" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">Decide</div>
          <h1 style={{ marginTop: 4 }}>Scenario lab</h1>
          <div className="muted small" style={{ marginTop: 4, maxWidth: 720 }}>
            A discrete-event model of one shift, run 220 times per scenario. Stops are drawn from
            this asset&apos;s own recorded stop rate and duration distribution — so the outcomes
            are reachable, not hypothetical.
          </div>
        </div>
      </div>

      <div className="grid g-1-2">
        {/* ---------------------------------------------------- controls */}
        <div className="card">
          <div className="card-head"><div><div className="card-title">Set up the shift</div>
            <div className="card-sub">Change one thing at a time</div></div></div>
          <div className="col" style={{ gap: 12 }}>
            <label className="field"><span>Asset</span>
              <select value={code} onChange={(e) => { setCode(e.target.value); setResult(null); }}>
                {(assets.data ?? []).map((a) => <option key={a.code} value={a.code}>{a.code} — {a.name}</option>)}
              </select>
            </label>
            {asset && (
              <div className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                <div className="row between">
                  <span className="tiny faint">Current risk</span>
                  {asset.risk?.score == null ? <Badge tone="unknown">no estimate</Badge> : <Badge band={asset.risk.band}>{pct(asset.risk.score, 0)}</Badge>}
                </div>
                <div className="tiny faint" style={{ marginTop: 4 }}>
                  Higher current risk raises the simulated breakdown rate — the scenario inherits
                  the machine&apos;s real condition rather than assuming a healthy machine.
                </div>
              </div>
            )}
            <label className="field"><span>Order quantity for this shift (pcs)</span>
              <input type="number" value={demand} onChange={(e) => setDemand(e.target.value)} /></label>
            <div className="hr-soft" />
            <div className="eyebrow">Planned maintenance window</div>
            <label className="field"><span>Start at minute {pmStart} of the shift</span>
              <input type="range" min={30} max={400} step={15} value={pmStart} onChange={(e) => setPmStart(Number(e.target.value))} /></label>
            <label className="field"><span>Duration: {pmDur} minutes</span>
              <input type="range" min={0} max={180} step={15} value={pmDur} onChange={(e) => setPmDur(Number(e.target.value))} /></label>
            <label className="field">
              <span>Manager decision</span>
              <select value={forced ? "force" : "planned"} onChange={(e) => setForced(e.target.value === "force")}>
                <option value="planned">Take the planned stop</option>
                <option value="force">Override — keep running to hit the order</option>
              </select>
            </label>
            {forced && (
              <div className="tiny faint" style={{ lineHeight: 1.5 }}>
                Overriding raises the simulated breakdown rate, because the machine keeps
                degrading. The twin does not block this decision — it prices it.
              </div>
            )}
            <label className="field"><span>Parallel heads / spindles</span>
              <input type="number" min={1} max={4} value={heads} onChange={(e) => setHeads(e.target.value)} /></label>
            <div className="row" style={{ gap: 8 }}>
              <button className="btn primary grow" onClick={() => run(false)} disabled={busy}>
                {busy ? "Simulating…" : "Run scenario"}
              </button>
              <button className="btn" onClick={() => run(true)} disabled={busy || !result}>Save</button>
            </div>
            {pmDur === 0 && <div className="tiny faint">No maintenance window — this is the do-nothing baseline.</div>}
          </div>
        </div>

        {/* ---------------------------------------------------- result */}
        <div className="col">
          {err && <Note kind="danger">{err}</Note>}
          {!result && !busy && (
            <div className="card" style={{ display: "grid", placeItems: "center", minHeight: 300, textAlign: "center" }}>
              <div>
                <div style={{ fontSize: "1.6rem", opacity: 0.35 }}>◑</div>
                <div className="muted" style={{ marginTop: 8 }}>Run a scenario to compare it against the current shift.</div>
                <div className="tiny faint" style={{ marginTop: 4, maxWidth: 380 }}>
                  The baseline is the same asset with no planned stop. Both are simulated on the
                  same seed, so the difference you see is caused by the intervention.
                </div>
              </div>
            </div>
          )}
          {busy && <Loading label="Running 220 simulated shifts" />}
          {result && !busy && (
            <>
              <div className="grid g2">
                <ScenarioCard title="Model of this shift as-is" data={result.baseline} tone="var(--text-2)" />
                <ScenarioCard title={forced ? "Manager override — forced run" : pmDur ? `With ${pmDur} min planned stop` : "No change"} data={result.scenario}
                  tone={result.delta.good_units >= 0 ? "var(--green)" : "var(--amber)"} />
              </div>

              <div className="card">
                <div className="card-head"><div><div className="card-title">What changes</div>
                  <div className="card-sub">Median outcome difference, with the honest direction</div></div></div>
                <div className="grid g4">
                  <Delta label="Good pieces" value={result.delta.good_units} suffix=" pcs" good={result.delta.good_units >= 0} />
                  <Delta label="Downtime" value={result.delta.downtime_minutes} suffix=" min" good={result.delta.downtime_minutes <= 0} invert />
                  <Delta label="Breakdown risk" value={result.delta.breakdown_risk_change * 100} suffix=" pts" good={result.delta.breakdown_risk_change <= 0} invert />
                  <Delta label="Worst-case (P10)" value={result.delta.worst_case_units_change} suffix=" pcs" good={result.delta.worst_case_units_change >= 0} />
                </div>
                <div className="hr-soft" />
                <Note kind={interpretation(result).kind}>
                  {interpretation(result).text}
                </Note>
              </div>

              <div className="card">
                <div className="card-head"><div><div className="card-title">Outcome distribution</div>
                  <div className="card-sub">220 simulated shifts — how often each result happens</div></div></div>
                <ResponsiveContainer width="100%" height={150}>
                  <BarChart data={histData} margin={{ top: 4, right: 6, left: -26, bottom: 0 }}>
                    <CartesianGrid stroke="#17223a" vertical={false} />
                    <XAxis dataKey="label" tickLine={false} axisLine={false} />
                    <YAxis tickLine={false} axisLine={false} />
                    <Tooltip contentStyle={{ background: "#0a1120", border: "1px solid #1e2b44", borderRadius: 8, fontSize: ".75rem" }} />
                    <Bar dataKey="baseline" name="Baseline" fill="#2b3a58" radius={[2, 2, 0, 0]} />
                    <Bar dataKey="scenario" name="Scenario" fill="#3b8ffb" radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>

              <div className="card">
                <div className="card-head"><div><div className="card-title">Assumptions this run used</div>
                  <div className="card-sub">If you cannot defend these, do not quote the result</div></div></div>
                <div className="scroll-x">
                  <table>
                    <tbody>
                      <tr><td>Stop rate per shift (recorded)</td><td className="num">
                        {Object.entries(result.baseline.assumptions.stop_rates_per_shift).map(([k, v]) => `${k}: ${v}`).join(" · ")}
                      </td></tr>
                      <tr><td>Breakdown rate multiplier</td><td className="num">×{result.scenario.assumptions.breakdown_rate_multiplier}</td></tr>
                      <tr><td>Maintenance effect on breakdowns</td><td className="num">×{result.scenario.assumptions.maintenance_effect_on_breakdowns}</td></tr>
                      <tr><td>Condition pressure</td><td className="num">{result.scenario.assumptions.condition_pressure} σ</td></tr>
                      <tr><td>Ideal cycle time</td><td className="num">{result.scenario.assumptions.cycle_time_s} s</td></tr>
                      <tr><td>Method</td><td className="num">{result.scenario.assumptions.method}</td></tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* saved scenarios */}
      <div className="card">
        <div className="card-head"><div><div className="card-title">Saved comparisons</div>
          <div className="card-sub">Kept with the assumptions, so a decision can be revisited</div></div></div>
        {(saved.data ?? []).length === 0 && <div className="empty">No scenarios saved yet. Run one and press Save.</div>}
        <div className="grid g3">
          {(saved.data ?? []).map((s) => (
            <div key={s.id} className="card pad-sm" style={{ background: "var(--panel-2)" }}>
              <div className="row between">
                <span className="small strong">{s.asset_code}</span>
                <span className="tiny faint">{s.created_at.slice(0, 10)}</span>
              </div>
              <div className="tiny faint" style={{ margin: "3px 0 6px" }}>{s.name}</div>
              <div className="row between">
                <span className="tiny muted">Good pieces</span>
                <span className="mono small" style={{ color: s.result.good_units >= s.baseline.good_units ? "var(--green)" : "var(--red)" }}>
                  {s.result.good_units >= s.baseline.good_units ? "+" : ""}{s.result.good_units - s.baseline.good_units}
                </span>
              </div>
              <div className="row between">
                <span className="tiny muted">Breakdown risk</span>
                <span className="mono small">{pct(s.result.probability_of_breakdown, 0)} vs {pct(s.baseline.probability_of_breakdown, 0)}</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ScenarioCard({ title, data, tone }) {
  return (
    <div className="card pad-sm">
      <div className="card-title" style={{ fontSize: ".8rem", color: tone }}>{title}</div>
      <div className="row" style={{ alignItems: "flex-end", gap: 8, marginTop: 6 }}>
        <span className="kpi-value sm" style={{ color: tone }}>{num(data.good_units)}</span>
        <span className="tiny faint" style={{ marginBottom: 3 }}>good pieces</span>
      </div>
      <div className="tiny faint mono" style={{ marginBottom: 8 }}>
        P10 {num(data.good_units_p10)} · P90 {num(data.good_units_p90)}
      </div>
      <div className="kv" style={{ fontSize: ".76rem" }}>
        <dt>Downtime</dt><dd>{mins(data.downtime_minutes)}</dd>
        <dt>Breakdown chance</dt><dd>{pct(data.probability_of_breakdown, 0)}</dd>
        {data.probability_missing_demand != null && <><dt>Misses order</dt><dd>{pct(data.probability_missing_demand, 0)}</dd></>}
        <dt>Reject rate</dt><dd>{pct(data.reject_rate)}</dd>
      </div>
      <div style={{ marginTop: 8 }}>
        <Meter value={1 - data.downtime_minutes / data.shift_minutes} color={tone} height={4} />
      </div>
    </div>
  );
}

function Delta({ label, value, suffix, good, invert }) {
  const v = Number(value.toFixed(1));
  return (
    <div>
      <div className="tiny faint">{label}</div>
      <div className="mono" style={{ fontSize: "1.05rem", color: good ? "var(--green)" : "var(--red)" }}>
        {v > 0 ? "+" : ""}{v}{suffix}
      </div>
    </div>
  );
}

function interpretation(r) {
  const d = r.delta;
  const lost = d.good_units < 0 ? Math.abs(d.good_units) : 0;
  const riskDrop = -d.breakdown_risk_change;
  if (d.good_units >= 0) {
    return { kind: "ok", text: `This intervention improves output as well as condition. Median good pieces rise ${d.good_units}, with no sacrifice.` };
  }
  if (riskDrop > 0.15) {
    return {
      kind: "info",
      text: `You give up ${lost} pieces in the median shift, but the chance of an unplanned breakdown drops ${(riskDrop * 100).toFixed(0)} points. Whether that trade is worth it depends on what a breakdown costs you here — compare it against the Repair-now card on the asset page, which prices exactly that.`,
    };
  }
  if (riskDrop <= 0.02 && lost > 0) {
    return {
      kind: "warn",
      text: `This stop costs ${lost} pieces and does not meaningfully reduce breakdown risk on this machine. If the goal is maintenance, the asset's condition may not be the binding constraint — check the loss Pareto first.`,
    };
  }
  return { kind: "info", text: `Net effect: ${d.good_units} good pieces and ${(riskDrop * 100).toFixed(0)} points of breakdown risk.` };
}
