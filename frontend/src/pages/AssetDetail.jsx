import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Area, AreaChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "../api.js";
import {
  Badge, BAND_LABEL, ErrorBox, Hint, Loading, Meter, Modal, Note, REASON_COLOR, REASON_LABEL,
  ago, dateShort, dateTime, inr, mins, num, pct, useFetch,
} from "../ui.jsx";

const METRIC_META = {
  vibration_mm_s: { label: "Vibration", unit: "mm/s", goodBelow: true, note: "Bearing and spindle condition. Rising vibration is the earliest mechanical warning a machine gives." },
  bearing_temp_c: { label: "Bearing temp", unit: "°C", goodBelow: true, note: "Heat from friction. Follows vibration by hours-to-days." },
  spindle_load_pct: { label: "Spindle load", unit: "%", goodBelow: true, note: "Load needed to cut. Rising load at constant feed means the tool or bearing is fighting back." },
  hydraulic_pressure_bar: { label: "Hydraulic pressure", unit: "bar", goodBelow: false, note: "Clamping and turret pressure. Falling pressure means a leak or a worn pump." },
  coolant_temp_c: { label: "Coolant temp", unit: "°C", goodBelow: true, note: "Coolant carries heat away. Hotter coolant means the heat load is climbing." },
  wheel_dress_index: { label: "Wheel dress index", unit: "idx", goodBelow: false, note: "Grinding wheel sharpness. High index = wheel is glazing." },
  discharge_pressure_bar: { label: "Discharge pressure", unit: "bar", goodBelow: false, note: "Compressor output pressure. Falling pressure at constant demand = internal leak." },
  oil_temp_c: { label: "Oil temp", unit: "°C", goodBelow: true, note: "Lubricant condition. Hot oil loses film strength and accelerates wear." },
  motor_current_a: { label: "Motor current", unit: "A", goodBelow: true, note: "Electrical effort. Rising current at steady output signals mechanical resistance." },
  dew_point_c: { label: "Dew point", unit: "°C", goodBelow: true, note: "Moisture carry-over; affects air quality and downstream tools." },
  chilled_flow_lpm: { label: "Chilled flow", unit: "L/min", goodBelow: false, note: "Coolant delivery. Falling flow is a blocked strainer or failing pump." },
  supply_temp_c: { label: "Supply temp", unit: "°C", goodBelow: true, note: "Chilled water temperature leaving the unit." },
  refrigerant_pressure_bar: { label: "Refrigerant pressure", unit: "bar", goodBelow: false, note: "Charge condition of the refrigerant circuit." },
  positional_accuracy_mm: { label: "Positional accuracy", unit: "mm", goodBelow: true, note: "Metrology drift directly becomes out-of-tolerance parts." },
  ambient_temp_c: { label: "Ambient temp", unit: "°C", goodBelow: true, note: "Thermal environment of the inspection room." },
  probe_load_pct: { label: "Probe load", unit: "%", goodBelow: true, note: "Inspection cycle utilisation." },
  line_speed_pcs_min: { label: "Line speed", unit: "pcs/min", goodBelow: false, note: "Packaging throughput against the set speed." },
  seal_torque_nm: { label: "Seal torque", unit: "Nm", goodBelow: true, note: "Seal jaw force. Rising torque means the jaw is binding." },
};

const TABS = [
  ["condition", "Condition"],
  ["performance", "Performance"],
  ["risk", "Risk & evidence"],
  ["history", "History"],
  ["data", "Data quality"],
];

export default function AssetDetail({ code }) {
  const [days, setDays] = useState(30);
  const [tab, setTab] = useState("condition");
  const [woOpen, setWoOpen] = useState(false);
  const { data, loading, error, refetch } = useFetch(() => api.asset(code, days), [code, days]);
  const mw = useFetch(() => api.maintenanceWindow(code), [code]);

  if (error) return <div className="content"><ErrorBox error={error} onRetry={refetch} /></div>;
  if (loading || !data) return <div className="content"><Loading label={`Reading ${code} records`} /></div>;

  const a = data.asset;
  const r = data.risk;
  const o = data.oee;

  return (
    <div className="content">
      {/* header */}
      <div className="row between wrap" style={{ alignItems: "flex-start" }}>
        <div>
          <div className="row" style={{ gap: 9 }}>
            <h1 className="mono">{a.code}</h1>
            {r.score == null ? <Badge tone="unknown">no estimate</Badge> : <Badge band={r.band}>{BAND_LABEL[r.band]}</Badge>}
            <span className="badge neutral">criticality {a.criticality}</span>
          </div>
          <div className="muted small" style={{ marginTop: 3 }}>
            {a.name} · {a.line} · commissioned {a.commissioned}
          </div>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <div className="pill-tabs">
            {[7, 30, 90].map((d) => <button key={d} className={d === days ? "on" : ""} onClick={() => setDays(d)}>{d}d</button>)}
          </div>
          <button className="btn primary sm" onClick={() => setWoOpen(true)}>Raise work order</button>
        </div>
      </div>

      {/* headline strip */}
      <div className="grid g4">
        <div className="card pad-sm kpi">
          <div className="kpi-label">{o.oee_applicable ? "OEE" : "Availability"}</div>
          <div className="kpi-value">{o.oee_applicable ? pct(o.oee) : pct(o.availability)}</div>
          <div className="kpi-foot">
            {o.oee_applicable
              ? <>{pct(o.availability)} avail · {pct(o.performance)} perf · {pct(o.quality)} qual</>
              : <>utility asset — no production output to measure</>}
          </div>
          <Meter value={o.oee_applicable ? o.oee : o.availability} height={4} />
        </div>
        <div className="card pad-sm kpi">
          <div className="kpi-label">48 h failure risk</div>
          <div className="kpi-value" style={{ color: r.score == null ? "var(--text-3)" : "inherit" }}>
            {r.score == null ? "—" : pct(r.score, 0)}
          </div>
          <div className="kpi-foot">
            {r.score == null ? data.gate.reason : `Model ${r.model_version} · threshold ${pct(r.threshold, 0)}`}
          </div>
          {r.score != null && (
            <Meter value={r.score} color={r.band === "critical" ? "var(--red)" : r.band === "high" ? "var(--amber)" : "var(--green)"} height={4} />
          )}
        </div>
        <div className="card pad-sm kpi">
          <div className="kpi-label">Condition drift</div>
          <div className="kpi-value">{data.signature_distance.toFixed(2)}<span className="kpi-unit">σ</span></div>
          <div className="kpi-foot">Distance from this machine&apos;s learned normal</div>
        </div>
        <div className="card pad-sm kpi">
          <div className="kpi-label">Downtime cost, {days} d</div>
          <div className="kpi-value" style={{ color: "var(--amber)" }}>{inr(data.loss_cost_inr)}</div>
          <div className="kpi-foot">{mins(o.downtime_minutes)} lost at {inr(a.downtime_cost_per_hour_inr)}/h</div>
        </div>
      </div>

      {r.score == null && (
        <Note kind="warn">
          <b>No risk estimate is shown, on purpose.</b> {data.gate.reason} A system that always
          produces a red or green indicator is worse than one that says when it does not know.
        </Note>
      )}

      <div className="row between wrap">
        <div className="pill-tabs">
          {TABS.map(([k, label]) => <button key={k} className={k === tab ? "on" : ""} onClick={() => setTab(k)}>{label}</button>)}
        </div>
        <span className="tiny faint">window: last {days} days</span>
      </div>

      {tab === "condition" && <Condition data={data} />}
      {tab === "performance" && <Performance data={data} />}
      {tab === "risk" && <Risk data={data} mw={mw.data} mwLoading={mw.loading} />}
      {tab === "history" && <History data={data} />}
      {tab === "data" && <DataQuality data={data} />}

      {woOpen && <WorkOrderModal asset={a} risk={r} onClose={() => setWoOpen(false)} onDone={refetch} />}
    </div>
  );
}

/* ------------------------------------------------------------ condition ---- */
function Condition({ data }) {
  const highlight = data.metrics.slice(0, 3).map((m) => m.metric);
  const available = data.metrics.map((m) => m.metric).filter((m) => data.timeline.some((t) => t[m] != null));
  return (
    <div className="grid g-3-2">
      <div className="card">
        <div className="card-head">
          <div>
            <div className="card-title">Signal history</div>
            <div className="card-sub">Last 120 samples · dashed line is the learned normal (median of the window)</div>
          </div>
        </div>
        <div className="col" style={{ gap: 14 }}>
          {(highlight.length ? highlight : available.slice(0, 3)).map((m) => {
            const meta = METRIC_META[m] ?? { label: m, unit: "" };
            const stat = data.metrics.find((x) => x.metric === m);
            const series = data.timeline.filter((t) => t[m] != null);
            return (
              <div key={m}>
                <div className="row between" style={{ marginBottom: 2 }}>
                  <span className="small" style={{ fontWeight: 550 }}>
                    {meta.label} <span className="faint tiny">({meta.unit})</span>
                  </span>
                  <span className="row" style={{ gap: 7 }}>
                    <span className="tiny mono faint">normal ≈ {stat?.baseline}</span>
                    <span className={`badge ${stat?.flag === "abnormal" ? "critical" : stat?.flag === "drifting" ? "high" : "healthy"}`}>
                      {stat ? `${stat.z > 0 ? "+" : ""}${stat.z}σ` : "—"}
                    </span>
                  </span>
                </div>
                <ResponsiveContainer width="100%" height={86}>
                  <AreaChart data={series} margin={{ top: 2, right: 4, left: -34, bottom: 0 }}>
                    <defs>
                      <linearGradient id={`g-${m}`} x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#3b8ffb" stopOpacity={0.3} />
                        <stop offset="100%" stopColor="#3b8ffb" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid stroke="#17223a" vertical={false} />
                    <XAxis dataKey="at" hide />
                    <YAxis domain={["auto", "auto"]} tickLine={false} axisLine={false} width={44} />
                    <ReferenceLine y={stat?.baseline} stroke="#6c7f9c" strokeDasharray="3 3" strokeWidth={1} />
                    <Tooltip
                      contentStyle={{ background: "#0a1120", border: "1px solid #1e2b44", borderRadius: 8, fontSize: ".75rem" }}
                      labelFormatter={(v) => dateTime(v)}
                      formatter={(v) => [`${v} ${meta.unit}`, meta.label]}
                    />
                    <Area type="monotone" dataKey={m} stroke="#3b8ffb" strokeWidth={1.7} fill={`url(#g-${m})`} dot={false} />
                  </AreaChart>
                </ResponsiveContainer>
                <div className="tiny faint" style={{ marginTop: 1 }}>{meta.note}</div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="col">
        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">Channel status</div>
            <div className="card-sub">Every channel against this machine&apos;s own normal</div>
          </div></div>
          <div className="col" style={{ gap: 8 }}>
            {data.metrics.map((m) => {
              const meta = METRIC_META[m.metric] ?? { label: m.metric, unit: "" };
              return (
                <div key={m.metric}>
                  <div className="row between">
                    <span className="small">{meta.label}</span>
                    <span className="row" style={{ gap: 6 }}>
                      <span className="mono tiny">{m.value}<span className="faint"> {meta.unit}</span></span>
                      <span className="badge" style={{
                        background: m.flag === "abnormal" ? "var(--red-dim)" : m.flag === "drifting" ? "var(--amber-dim)" : "rgba(255,255,255,.04)",
                        color: m.flag === "abnormal" ? "var(--red)" : m.flag === "drifting" ? "var(--amber)" : "var(--text-2)",
                      }}>{m.z > 0 ? "+" : ""}{m.z}σ</span>
                    </span>
                  </div>
                  <div className="meter thin" style={{ marginTop: 3 }}>
                    <span style={{
                      width: `${Math.min(100, Math.abs(m.z) * 20)}%`,
                      background: m.flag === "abnormal" ? "var(--red)" : m.flag === "drifting" ? "var(--amber)" : "var(--green)",
                      marginLeft: m.z < 0 ? "auto" : 0,
                    }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
        <div className="card pad-sm">
          <div className="tiny faint" style={{ lineHeight: 1.5 }}>
            <b className="strong">How to read a σ (sigma) value:</b> it is how many typical spreads this
            reading sits away from the machine&apos;s usual level. Under 2 is normal variation.
            2–2.5 is drifting. Above 2.5 means the channel has genuinely moved.
          </div>
        </div>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------- performance ---- */
function Performance({ data }) {
  const o = data.oee, p = data.oee_previous;
  const [recent, setRecent] = useState(null);
  const shifts = useFetch(() => api.shifts(data.asset.code, 45), [data.asset.code]);
  const rows = [...(shifts.data ?? [])].reverse().map((s) => ({
    ...s,
    label: `${s.production_date.slice(5)} ${s.shift}`,
    avail: 1 - s.downtime_minutes / s.planned_minutes,
    good: s.units_produced - s.units_rejected,
  }));
  return (
    <div className="grid g-3-2">
      <div className="card">
        <div className="card-head"><div>
          <div className="card-title">Shift ledger</div>
          <div className="card-sub">Availability and good output per recorded shift</div>
        </div></div>
        <ResponsiveContainer width="100%" height={210}>
          <LineChart data={rows} margin={{ top: 4, right: 8, left: -26, bottom: 0 }}>
            <CartesianGrid stroke="#17223a" vertical={false} />
            <XAxis dataKey="label" tickLine={false} axisLine={false} interval={Math.ceil(rows.length / 8)} />
            <YAxis yAxisId="l" domain={[0, 1]} tickFormatter={(v) => `${v * 100}%`} tickLine={false} axisLine={false} />
            <YAxis yAxisId="r" orientation="right" tickLine={false} axisLine={false} width={40} />
            <Tooltip contentStyle={{ background: "#0a1120", border: "1px solid #1e2b44", borderRadius: 8, fontSize: ".75rem" }} />
            <Line yAxisId="l" type="monotone" dataKey="avail" name="Availability" stroke="#3b8ffb" strokeWidth={1.8} dot={false} />
            <Line yAxisId="r" type="monotone" dataKey="good" name="Good pieces" stroke="#35d18b" strokeWidth={1.4} dot={false} />
          </LineChart>
        </ResponsiveContainer>
        <div className="hr-soft" />
        <div className="scroll-x" style={{ maxHeight: 220, overflowY: "auto" }}>
          <table>
            <thead><tr><th>Date</th><th>Shift</th><th className="num">Planned</th><th className="num">Down</th><th className="num">Produced</th><th className="num">Rejected</th><th>Note</th></tr></thead>
            <tbody>
              {(shifts.data ?? []).map((s) => (
                <tr key={`${s.production_date}-${s.shift}`}>
                  <td className="mono tiny">{s.production_date}</td>
                  <td><span className="badge neutral">{s.shift}</span></td>
                  <td className="num">{s.planned_minutes}</td>
                  <td className="num">{s.downtime_minutes}</td>
                  <td className="num">{num(s.units_produced)}</td>
                  <td className="num">{s.units_rejected}</td>
                  <td className="tiny faint" style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {s.operator_note || "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="col">
        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">OEE decomposition</div>
            <div className="card-sub">Compared with the previous equal window</div>
          </div></div>
          <div className="col" style={{ gap: 12 }}>
            {[["Availability", o.availability, p?.availability], ["Performance", o.performance, p?.performance], ["Quality", o.quality, p?.quality]].map(([label, v, prev]) => (
              <div key={label}>
                <div className="row between">
                  <span className="small">{label}</span>
                  <span className="row" style={{ gap: 7 }}>
                    {prev != null && <span className="tiny mono" style={{ color: v > prev ? "var(--green)" : "var(--red)" }}>
                      {v > prev ? "▲" : "▼"} {Math.abs((v - prev) * 100).toFixed(1)}
                    </span>}
                    <span className="mono small">{v != null ? pct(v) : "n/a"}</span>
                  </span>
                </div>
                <Meter value={v ?? 0} color={v == null ? "var(--text-3)" : v > (prev ?? 0) ? "var(--green)" : "var(--amber)"} height={5} />
              </div>
            ))}
          </div>
          <div className="hr-soft" />
          {o.oee_applicable ? (
            <div className="kv">
              <dt>Planned time</dt><dd>{num(o.planned_minutes)} min</dd>
              <dt>Run time</dt><dd>{num(o.run_minutes)} min</dd>
              <dt>Pieces produced</dt><dd>{num(o.units)}</dd>
              <dt>Pieces rejected</dt><dd>{num(o.rejects)}</dd>
              <dt>Good pieces</dt><dd>{num(o.units - o.rejects)}</dd>
            </div>
          ) : (
            <div className="tiny faint">Utility asset: only availability is meaningful, so OEE is not
              fabricated for it. Its effect on production appears through the machines it supports.</div>
          )}
        </div>

        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">Lost time by reason</div>
            <div className="card-sub">Cost uses {inr(data.asset.downtime_cost_per_hour_inr)}/hour</div>
          </div></div>
          {data.loss_breakdown.length === 0 && <div className="empty">No downtime recorded in this window.</div>}
          <div className="col" style={{ gap: 7 }}>
            {data.loss_breakdown.map((l) => (
              <div className="row between" key={l.reason}>
                <span className="row" style={{ gap: 6 }}>
                  <span style={{ width: 6, height: 6, borderRadius: 2, background: REASON_COLOR[l.reason] ?? "var(--blue)" }} />
                  <span className="small">{l.label}</span>
                </span>
                <span className="row" style={{ gap: 10 }}>
                  <span className="tiny mono faint">{mins(l.minutes)}</span>
                  <span className="tiny mono" style={{ color: "var(--amber)" }}>{inr(l.cost_inr)}</span>
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- risk ---- */
function Risk({ data, mw, mwLoading }) {
  const r = data.risk;
  return (
    <div className="grid g-3-2">
      <div className="col">
        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">Why the twin flagged this</div>
            <div className="card-sub">Evidence, in the order the model weighted it</div>
          </div></div>
          {data.evidence.length === 0 && <div className="empty">No abnormal evidence. The machine is behaving as usual.</div>}
          <div className="timeline">
            {data.evidence.map((e, i) => (
              <div className="tl-item" key={i}>
                <span className="tl-dot" style={{
                  background: e.kind === "signal" ? "var(--blue)" : e.kind === "trend" ? "var(--violet)" : "var(--amber)",
                }} />
                <div>
                  <span className="badge neutral" style={{ fontSize: ".62rem", marginBottom: 4 }}>{e.kind}</span>
                  <div className="small" style={{ color: "var(--text-2)" }}>{e.text}</div>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">Model output</div>
            <div className="card-sub">Raw numbers, including the ones that weaken the case</div>
          </div></div>
          <div className="kv">
            <dt>48 h risk</dt><dd>{r.score == null ? "—" : pct(r.score, 1)}</dd>
            <dt>Band</dt><dd>{BAND_LABEL[r.band]}</dd>
            <dt>Alert threshold</dt><dd>{r.threshold == null ? "—" : pct(r.threshold)}</dd>
            <dt>Consecutive samples above threshold</dt><dd>{r.sustained_samples}</dd>
            <dt>Estimated remaining-useful-life band</dt><dd>{r.rul_band ?? "—"}</dd>
            <dt>Condition drift (σ)</dt><dd>{data.signature_distance.toFixed(2)}</dd>
            <dt>Model</dt><dd style={{ fontSize: ".74rem" }}>{r.model_version}</dd>
          </div>
          <div className="hr-soft" />
          <Note>
            An alert is only raised when <b>two consecutive samples</b> cross the threshold
            <i> and</i> nothing was raised for that asset in the last 24 hours. Without that rule
            the model produced about 7 alerts per asset-week; with it, about 1.4 — the number
            quoted on the Models page.
          </Note>
        </div>
      </div>

      <div className="col">
        <div className="card">
          <div className="card-head"><div>
            <div className="card-title">Repair now, or keep running?</div>
            <div className="card-sub">Expected value over the next 14 days</div>
          </div></div>
          {mwLoading && <Loading label="Pricing both options" />}
          {mw && !mw.available && <div className="empty">{mw.reason}</div>}
          {mw?.available && (
            <>
              <div className="grid g2" style={{ marginBottom: 12 }}>
                <div className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                  <div className="kpi-label">Run to failure</div>
                  <div className="kpi-value sm" style={{ color: "var(--red)" }}>{inr(mw.run_to_failure.expected_cost_inr)}</div>
                  <div className="kpi-foot">expected · {mw.inputs.window_failure_probability * 100}% chance of a stop</div>
                </div>
                <div className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                  <div className="kpi-label">Planned window</div>
                  <div className="kpi-value sm" style={{ color: "var(--green)" }}>{inr(mw.planned_intervention.expected_cost_inr)}</div>
                  <div className="kpi-foot">expected · {mw.planned_intervention.downtime_hours} h booked</div>
                </div>
              </div>
              <Note kind={mw.expected_saving_inr > 0 ? "ok" : "info"}>
                <b>{mw.recommendation}.</b> Expected difference of{" "}
                <b>{inr(Math.abs(mw.expected_saving_inr))}</b> over two weeks.
                {" "}{mw.model_note}
              </Note>
              <div className="hr-soft" />
              <div className="kv">
                <dt>48 h risk used</dt><dd>{pct(mw.inputs.risk_48h)}</dd>
                <dt>Failure probability in window</dt><dd>{pct(mw.inputs.window_failure_probability)}</dd>
                <dt>Historical unplanned repair</dt><dd>{mw.inputs.historical_unplanned_repair_hours} h</dd>
                <dt>Faults in record</dt><dd>{mw.inputs.historical_faults}</dd>
                <dt>Scrap estimate if it fails</dt><dd>{inr(mw.inputs.scrap_cost_estimate_inr)}</dd>
              </div>
            </>
          )}
        </div>
        <div className="card">
          <div className="card-head"><div><div className="card-title">Past faults on this asset</div></div></div>
          {data.faults.length === 0 ? <div className="empty">No faults recorded in the window.</div> : (
            <div className="col" style={{ gap: 8 }}>
              {data.faults.map((f) => (
                <div key={f.id} className="row between">
                  <div>
                    <div className="small">{f.component}</div>
                    <div className="tiny faint">{dateTime(f.detected_at)}</div>
                  </div>
                  <div style={{ textAlign: "right" }}>
                    <Badge band={f.severity === "major" ? "critical" : "high"}>{f.severity}</Badge>
                    <div className="tiny faint mono">{mins(f.repair_minutes)}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------- history ---- */
function History({ data }) {
  const items = [
    ...data.faults.map((f) => ({ at: f.detected_at, kind: "fault", title: f.component, detail: `${f.severity} · ${f.repair_minutes} min repair` })),
    ...data.interventions.map((i) => ({ at: i.at, kind: i.kind, title: i.description, detail: `${i.downtime_min} min` })),
  ].sort((a, b) => new Date(b.at) - new Date(a.at));
  return (
    <div className="grid g2">
      <div className="card">
        <div className="card-head"><div><div className="card-title">Machine history</div>
          <div className="card-sub">Faults and interventions, newest first</div></div></div>
        {items.length === 0 && <div className="empty">No events recorded.</div>}
        <div className="timeline">
          {items.map((i, idx) => (
            <div className="tl-item" key={idx}>
              <span className="tl-dot" style={{ background: i.kind === "fault" || i.kind === "repair" ? "var(--red)" : "var(--green)" }} />
              <div>
                <div className="row between">
                  <span className="small strong">{i.title}</span>
                  <span className="tiny faint mono">{dateShort(i.at)}</span>
                </div>
                <div className="tiny faint">{i.detail}</div>
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="card">
        <div className="card-head"><div><div className="card-title">Recent shift notes</div>
          <div className="card-sub">What the supervisor actually wrote</div></div></div>
        <div className="col" style={{ gap: 9 }}>
          {data.shifts_recent.filter((s) => s.operator_note).reverse().map((s) => (
            <div key={`${s.production_date}-${s.shift}`} className="card pad-sm" style={{ background: "var(--panel-2)" }}>
              <div className="tiny faint mono">{s.production_date} · shift {s.shift} · {s.recorded_by}</div>
              <div className="small" style={{ marginTop: 3 }}>&ldquo;{s.operator_note}&rdquo;</div>
            </div>
          ))}
          {data.shifts_recent.filter((s) => s.operator_note).length === 0 && <div className="empty">No notes in this window.</div>}
        </div>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------- data quality -- */
function DataQuality({ data }) {
  const q = data.data_quality;
  return (
    <div className="grid g2">
      <div className="card">
        <div className="card-head"><div><div className="card-title">How much do we actually know?</div>
          <div className="card-sub">A trust score of 100 means a complete, fully-detailed record</div></div></div>
        <div className="row" style={{ gap: 16, alignItems: "flex-end", marginBottom: 10 }}>
          <div className="kpi-value" style={{ color: q.trust_score > 85 ? "var(--green)" : q.trust_score > 65 ? "var(--amber)" : "var(--red)" }}>
            {q.trust_score}<span className="kpi-unit">/100</span>
          </div>
          <div className="grow"><Meter value={q.trust_score} max={100} color={q.trust_score > 85 ? "var(--green)" : "var(--amber)"} /></div>
        </div>
        <div className="kv">
          <dt>Telemetry samples</dt><dd>{num(q.telemetry_samples)} / {num(q.expected_samples)} expected</dd>
          <dt>Completeness</dt><dd>{q.completeness_pct}%</dd>
          <dt>Shift records</dt><dd>{q.shifts_recorded}</dd>
          <dt>Days with no record</dt><dd>{q.missing_days}</dd>
          <dt>Shifts without downtime reason</dt><dd>{q.shifts_without_downtime_detail}</dd>
        </div>
        <div className="hr-soft" />
        <Note>{q.note}</Note>
      </div>
      <div className="card">
        <div className="card-head"><div><div className="card-title">What this asset can and cannot support</div></div></div>
        <div className="col" style={{ gap: 10 }}>
          {[
            [q.completeness_pct > 60, "Downtime and OEE reporting", "Needs a register row per shift."],
            [q.trust_score > 70, "Condition monitoring", "Needs a stable sensor history."],
            [q.completeness_pct > 85 && q.missing_days < 6, "Risk model inference", "Needs enough history to learn a normal."],
            [q.completeness_pct > 90 && q.missing_days < 3, "Reliable remaining-life estimate", "Needs dense, gap-free samples."],
          ].map(([ok, label, why]) => (
            <div className="row" style={{ gap: 9, alignItems: "flex-start" }}>
              <span style={{
                width: 18, height: 18, borderRadius: 5, display: "grid", placeItems: "center", flex: "none",
                background: ok ? "var(--green-dim)" : "var(--amber-dim)",
                color: ok ? "var(--green)" : "var(--amber)", fontSize: 11, fontWeight: 800,
              }}>{ok ? "✓" : "!"}</span>
              <div>
                <div className="small strong">{label}</div>
                <div className="tiny faint">{ok ? why : `Not yet — ${why.toLowerCase()}`}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="hr-soft" />
        <div className="tiny faint">
          The gate is enforced in the backend, not just displayed. If a file drops this asset
          below the threshold, the risk endpoint returns <span className="mono">prediction unavailable</span>{" "}
          with the reason instead of a number.
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------- work order modal -- */
function WorkOrderModal({ asset, risk, onClose, onDone }) {
  const [title, setTitle] = useState(`Inspect condition — ${asset.code}`);
  const [priority, setPriority] = useState(risk.band === "critical" ? "critical" : risk.band === "high" ? "high" : "medium");
  const [detail, setDetail] = useState(
    `Twin reports ${risk.score == null ? "no estimate" : `${(risk.score * 100).toFixed(0)}% 48 h risk`}. Planned inspection.`
  );
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState(null);
  async function save() {
    setSaving(true); setErr(null);
    try {
      await api.createWO({ asset_code: asset.code, title, detail, priority, kind: "inspection", due_days: 3 });
      onDone?.(); onClose();
    } catch (e) { setErr(e.message); } finally { setSaving(false); }
  }
  return (
    <Modal title="Raise a work order" onClose={onClose}
      footer={<>
        <button className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn primary" onClick={save} disabled={saving}>{saving ? "Saving…" : "Create work order"}</button>
      </>}>
      <div className="col" style={{ gap: 11 }}>
        <label className="field"><span>Title</span><input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label className="field"><span>Priority</span>
          <select value={priority} onChange={(e) => setPriority(e.target.value)}>
            {["critical", "high", "medium", "low"].map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label className="field"><span>What the technician should do</span>
          <textarea rows={4} value={detail} onChange={(e) => setDetail(e.target.value)} />
        </label>
        <Note kind="info">
          This becomes an audit record. The twin keeps the predicted reason next to whatever the
          technician finds, so you can later check whether the model was right.
        </Note>
        {err && <Note kind="danger">{err}</Note>}
      </div>
    </Modal>
  );
}
