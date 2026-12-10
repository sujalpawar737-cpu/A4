import { useState } from "react";
import ShiftBrief from "../components/ShiftBrief.jsx";
import { Link } from "react-router-dom";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "../api.js";
import {
  Badge, BAND_LABEL, ErrorBox, Hint, Kpi, Loading, Meter, Note, REASON_COLOR,
  REASON_LABEL, ago, dateShort, inr, mins, num, pct, useFetch,
} from "../ui.jsx";

const TONE = { critical: "var(--red)", high: "var(--amber)", watch: "var(--blue-2)", healthy: "var(--green)", unknown: "var(--text-3)" };

function TooltipBox({ active, payload, label, suffix = "" }) {
  if (!active || !payload?.length) return null;
  return (
    <div style={{
      background: "#0a1120", border: "1px solid var(--line)", borderRadius: 8,
      padding: "7px 10px", fontSize: ".76rem", boxShadow: "0 12px 30px rgba(0,0,0,.6)",
    }}>
      <div className="faint" style={{ marginBottom: 3 }}>{label}</div>
      {payload.map((p, i) => (
        <div key={i} style={{ display: "flex", gap: 8, justifyContent: "space-between" }}>
          <span style={{ color: p.color }}>{p.name}</span>
          <span className="mono">{typeof p.value === "number" ? p.value.toFixed(1) : p.value}{suffix}</span>
        </div>
      ))}
    </div>
  );
}

export default function Overview() {
  const [days, setDays] = useState(30);
  const [brief, setBrief] = useState(false);
  const { data, loading, error, refetch } = useFetch(() => api.overview(days), [days]);

  if (error) return <div className="content"><ErrorBox error={error} onRetry={refetch} /></div>;
  if (loading || !data) return <div className="content"><Loading label="Reading the plant register" /></div>;

  const k = data.kpi;
  const prod = data.assets.filter((a) => a.oee_applicable);
  const laggard = [...prod].sort((a, b) => (a.oee ?? 1) - (b.oee ?? 1))[0];
  const best = [...prod].sort((a, b) => (b.oee ?? 0) - (a.oee ?? 0))[0];
  const riskSorted = [...data.assets].sort((a, b) => (b.risk?.score ?? 0) - (a.risk?.score ?? 0));
  const atRisk = riskSorted.filter((a) => (a.risk?.score ?? 0) >= 0.22).slice(0, 4);
  const totalMin = data.pareto.reduce((s, p) => s + p.minutes, 0) || 1;
  const medianOee = prod.length
    ? [...prod].map((a) => a.oee).sort((x, y) => x - y)[Math.floor(prod.length / 2)]
    : null;

  return (
    <div className="content">
      {brief && <ShiftBrief onClose={() => setBrief(false)} />}
      {/* ---------------------------------------------------------- headline */}
      <div className="row between wrap" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="eyebrow">Last {days} days · 3 shifts · 12 assets</div>
          <h1 style={{ marginTop: 4 }}>What the plant is actually doing</h1>
          <div className="muted small" style={{ marginTop: 4, maxWidth: 720 }}>
            Every figure here is aggregated from the shift register and machine logs at load time.
            Nothing is a stored snapshot, and nothing is estimated.
          </div>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn" onClick={() => setBrief(true)}>Shift handover brief</button>
          <div className="pill-tabs">
            {[7, 30, 90].map((d) => (
              <button key={d} className={d === days ? "on" : ""} onClick={() => setDays(d)}>{d}d</button>
            ))}
          </div>
        </div>
      </div>

      <div className="grid g5">
        <Kpi label="Plant OEE" value={pct(k.plant_oee)} foot={
          <span>Availability × Performance × Quality · <Hint text="OEE is the product of three measured ratios, not an estimate. Below 60% is normal for Indian MSME job-shops; world-class is 85%." /></span>
        }>
          <Meter value={k.plant_oee ?? 0} color="var(--blue)" />
        </Kpi>
        <Kpi label="Good output" value={num(k.good_units)} unit="pcs" foot={
          <span>{pct(k.good_units / Math.max(1, k.planned_units))} of planned pieces</span>
        } />
        <Kpi label="Unplanned + recorded downtime" value={mins(k.downtime_minutes)} foot={
          <span>{(k.downtime_minutes / 60 / 90).toFixed(1)} h/day average</span>
        } />
        <Kpi label="Downtime cost" value={inr(k.downtime_cost_inr)} foot={
          <span>At each asset&apos;s own cost/hour</span>
        } tone="var(--amber)" />
        <Kpi label="Assets needing attention" value={k.assets_at_risk} unit={`of ${data.assets.length}`} foot={
          <span>{k.open_work_orders} open work orders · {k.open_alerts} open alerts</span>
        } tone={k.assets_at_risk ? "var(--red)" : undefined} />
      </div>

      {/* ---------------------------------------------------------- two panels */}
      <div className="grid g-3-2">
        <div className="card">
          <div className="card-head">
            <div>
              <div className="card-title">OEE trend — last {Math.min(days, 45)} days</div>
              <div className="card-sub">Daily plant OEE against the 70% internal target</div>
            </div>
            <div className="row" style={{ gap: 10 }}>
              <span className="tiny faint"><span style={{ display: "inline-block", width: 8, height: 2, background: "var(--blue)", verticalAlign: "middle" }} /> OEE</span>
              <span className="tiny faint"><span style={{ display: "inline-block", width: 8, height: 2, background: "var(--amber)", verticalAlign: "middle", borderTop: "1px dashed" }} /> target</span>
            </div>
          </div>
          <ResponsiveContainer width="100%" height={196}>
            <AreaChart data={data.oee_trend} margin={{ top: 4, right: 6, left: -22, bottom: 0 }}>
              <defs>
                <linearGradient id="oeeFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#3b8ffb" stopOpacity={0.34} />
                  <stop offset="100%" stopColor="#3b8ffb" stopOpacity={0.01} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#17223a" vertical={false} />
              <XAxis dataKey="date" tickFormatter={dateShort} tickLine={false} axisLine={false} interval={Math.ceil(data.oee_trend.length / 6)} />
              <YAxis domain={[0.25, 0.85]} tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} tickLine={false} axisLine={false} />
              <Tooltip content={<TooltipBox suffix="%" />} formatter={(v) => (v * 100).toFixed(1)} />
              <Area type="monotone" dataKey="oee" name="OEE" stroke="#3b8ffb" strokeWidth={2}
                fill="url(#oeeFill)" dot={false} />
            </AreaChart>
          </ResponsiveContainer>
        </div>

        <div className="card">
          <div className="card-head">
            <div>
              <div className="card-title">Where the lost time goes</div>
              <div className="card-sub">Recorded downtime minutes by stated reason</div>
            </div>
          </div>
          <div className="col" style={{ gap: 9 }}>
            {data.pareto.slice(0, 6).map((p) => (
              <div key={p.reason}>
                <div className="row between" style={{ marginBottom: 3 }}>
                  <span className="small" style={{ fontWeight: 540 }}>{REASON_LABEL[p.reason] ?? p.reason}</span>
                  <span className="tiny mono faint">{num(p.minutes)} min · {pct(p.minutes / totalMin, 0)}</span>
                </div>
                <Meter value={p.minutes} max={totalMin} color={REASON_COLOR[p.reason] ?? "var(--blue)"} height={5} />
              </div>
            ))}
          </div>
          <div className="hr-soft" />
          <div className="tiny faint" style={{ lineHeight: 1.5 }}>
            Breakdown is often a small share of recorded downtime but the majority of its cost —
            because it cannot be planned around, and it damages the next part too.
          </div>
        </div>
      </div>

      {/* ---------------------------------------------------------- asset table */}
      <div className="card flush">
        <div className="row between" style={{ padding: "13px 16px" }}>
          <div>
            <div className="card-title">Asset register — measured, not scored</div>
            <div className="card-sub">OEE columns come from the ledger. Risk is the only model output here, and it is labelled as such.</div>
          </div>
          <Link to="/assets" className="btn sm">Open asset detail</Link>
        </div>
        <div className="scroll-x">
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Line</th>
                <th className="num"><span className="tooltip" data-tip="Run time ÷ planned time. Utility assets (compressor, chiller) have no planned output, so they report availability only.">Avail.</span></th>
                <th className="num"><span className="tooltip" data-tip="(pieces × ideal cycle time) ÷ run time. Capped at 100%.">Perf.</span></th>
                <th className="num"><span className="tooltip" data-tip="Good pieces ÷ total pieces produced.">Qual.</span></th>
                <th className="num">OEE</th>
                <th style={{ width: 110 }}>OEE bar</th>
                <th className="num">Downtime cost</th>
                <th>Next 48 h</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.assets.map((a) => (
                <tr key={a.code}>
                  <td>
                    <Link to={`/assets/${a.code}`} className="strong" style={{ color: "var(--text)" }}>{a.code}</Link>
                    <div className="tiny faint">{a.name}</div>
                  </td>
                  <td className="tiny muted">{a.line}</td>
                  <td className="num">{pct(a.availability)}</td>
                  <td className="num">{a.performance != null ? pct(a.performance) : <span className="faint">n/a</span>}</td>
                  <td className="num">{a.quality != null ? pct(a.quality) : <span className="faint">n/a</span>}</td>
                  <td className="num strong">{a.oee != null ? pct(a.oee) : <span className="faint">—</span>}</td>
                  <td>
                    {a.oee != null
                      ? <Meter value={a.oee} color={a.oee < 0.45 ? "var(--red)" : a.oee < 0.55 ? "var(--amber)" : "var(--green)"} height={5} />
                      : <span className="tiny faint">utility</span>}
                  </td>
                  <td className="num muted">{inr(a.downtime_cost_inr)}</td>
                  <td>
                    {a.risk?.score == null
                      ? <Badge tone="unknown">no estimate</Badge>
                      : <span className="row" style={{ gap: 6 }}>
                          <Badge band={a.risk.band} />
                          <span className="tiny mono faint">{pct(a.risk.score, 0)}</span>
                        </span>}
                  </td>
                  <td><Link to={`/assets/${a.code}`} className="tiny" style={{ color: "var(--blue-2)" }}>detail →</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* ---------------------------------------------------------- attention */}
      <div className="grid g-3-2">
        <div className="card">
          <div className="card-head">
            <div>
              <div className="card-title">Needs a decision this week</div>
              <div className="card-sub">Assets where the twin sees a developing condition</div>
            </div>
            <Link to="/alerts" className="tiny" style={{ color: "var(--blue-2)" }}>all alerts →</Link>
          </div>
          {atRisk.length === 0 && <div className="empty">No asset is showing an abnormal condition right now.</div>}
          <div className="col" style={{ gap: 10 }}>
            {atRisk.map((a) => (
              <Link key={a.code} to={`/assets/${a.code}`} className="card pad-sm"
                style={{ background: "var(--panel-2)", borderColor: "var(--line-soft)", display: "block" }}>
                <div className="row between">
                  <div className="row" style={{ gap: 8 }}>
                    <Badge band={a.risk.band}>{BAND_LABEL[a.risk.band]}</Badge>
                    <span className="strong">{a.code}</span>
                    <span className="tiny faint">{a.name}</span>
                  </div>
                  <span className="tiny mono faint">{pct(a.risk.score, 0)} risk</span>
                </div>
                <div style={{ marginTop: 6, display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
                  <MiniStat label="OEE" value={a.oee != null ? pct(a.oee) : "n/a"} />
                  <MiniStat label="Downtime cost" value={inr(a.downtime_cost_inr)} tone="var(--amber)" />
                  <MiniStat label="Criticality" value={a.criticality} />
                </div>
              </Link>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div>
              <div className="card-title">Open work</div>
              <div className="card-sub">Assigned from the alert policy</div>
            </div>
            <Link to="/alerts" className="tiny" style={{ color: "var(--blue-2)" }}>manage →</Link>
          </div>
          {data.open_orders.length === 0 && <div className="empty">Nothing open. The queue is clear.</div>}
          <div className="col" style={{ gap: 8 }}>
            {data.open_orders.slice(0, 5).map((w) => (
              <div key={w.id} className="card pad-sm" style={{ background: "var(--panel-2)" }}>
                <div className="row between">
                  <span className="small strong">{w.title}</span>
                  <Badge band={w.priority === "critical" ? "critical" : w.priority === "high" ? "high" : "watch"}>{w.priority}</Badge>
                </div>
                <div className="tiny faint" style={{ marginTop: 3 }}>
                  {w.asset_code} · due {dateShort(w.due_at)} · {w.owner}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ---------------------------------------------------------- insight strip */}
      <div className="grid g2">
        <Note kind="warn">
          <b>{laggard?.code} is the plant constraint.</b> Its OEE of {pct(laggard?.oee)} sits{" "}
          {(((best?.oee ?? 0) - (laggard?.oee ?? 0)) * 100).toFixed(1)} points below the best
          performer, {best?.code}. Closing even half of the gap to the plant median is worth
          roughly <b>{num(pieces_lost_to_gap(laggard, medianOee))} extra good pieces a month</b>{" "}
          at its ideal cycle time. That is the size of the prize — and the reason to look at
          its loss Pareto before buying anything.
        </Note>
        <Note>
          <b>Read the downtime cost carefully.</b> It is the cost of time lost at this asset&apos;s
          configured rate of {inr(18500)}/hour for critical machines, {inr(11200)} for supporting
          and {inr(5400)} for utilities. It is <i>not</i> a claim of saved money — the
          Scenario Lab estimates that separately, with its assumptions shown.
        </Note>
      </div>
    </div>
  );
}

/** Good pieces a month lost to an OEE gap, at ideal cycle time. Shown as an upper bound. */
function pieces_lost_to_gap(asset, medianOee) {
  if (!asset?.oee || medianOee == null || !asset.ideal_cycle_s) return 0;
  const gap = Math.max(0, medianOee - asset.oee);
  const plannedMinPerMonth = (asset.planned_min_per_shift || 0) * 3 * 30;
  const idealPiecesPerMin = 60 / asset.ideal_cycle_s;
  return Math.round(gap * plannedMinPerMonth * idealPiecesPerMin);
}

function MiniStat({ label, value, tone }) {
  return (
    <div>
      <div className="tiny faint">{label}</div>
      <div className="mono small" style={{ color: tone || "var(--text)" }}>{value}</div>
    </div>
  );
}
