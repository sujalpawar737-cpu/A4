import { Link } from "react-router-dom";
import { api } from "../api.js";
import { Badge, ErrorBox, Loading, Meter, inr, num, pct, useFetch } from "../ui.jsx";

const FAMILY_LABEL = {
  cnc_turning: "CNC turning", cnc_milling: "Machining centre", grinding: "Grinding",
  compressor: "Compressor", chiller: "Chiller", cmm: "Metrology", packaging: "Packaging",
};

export default function Assets() {
  const { data, loading, error, refetch } = useFetch(api.assets, []);
  if (error) return <div className="content"><ErrorBox error={error} onRetry={refetch} /></div>;
  if (loading || !data) return <div className="content"><Loading label="Loading the asset register" /></div>;

  const byLine = data.reduce((acc, a) => {
    (acc[a.line] ??= []).push(a);
    return acc;
  }, {});

  return (
    <div className="content">
      <div>
        <div className="eyebrow">Register</div>
        <h1 style={{ marginTop: 4 }}>Assets</h1>
        <div className="muted small" style={{ marginTop: 4 }}>
          Grouped the way the shop floor is laid out — by line, then utility. Condition comes from
          the model; the label under each card says what it is based on.
        </div>
      </div>

      {Object.entries(byLine).map(([line, assets]) => (
        <div key={line}>
          <div className="row between" style={{ margin: "6px 0 10px" }}>
            <div className="row" style={{ gap: 9 }}>
              <h2>{line}</h2>
              <span className="tiny faint">{assets.length} assets</span>
            </div>
            <span className="tiny faint mono">
              {num(assets.reduce((s, a) => s + (a.planned_min_per_shift || 0), 0))} planned min/shift
            </span>
          </div>
          <div className="grid g3">
            {assets.map((a) => <AssetCard key={a.code} a={a} />)}
          </div>
        </div>
      ))}
    </div>
  );
}

function AssetCard({ a }) {
  const score = a.risk?.score;
  const isUtility = !a.ideal_cycle_s;
  return (
    <Link to={`/assets/${a.code}`} className="card" style={{ display: "block", color: "inherit" }}>
      <div className="row between" style={{ alignItems: "flex-start" }}>
        <div style={{ minWidth: 0 }}>
          <div className="row" style={{ gap: 7 }}>
            <h3 className="mono" style={{ fontSize: ".95rem" }}>{a.code}</h3>
            <span className="badge neutral" style={{ fontSize: ".62rem" }}>{a.criticality}</span>
          </div>
          <div className="tiny muted" style={{ marginTop: 2, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {a.name}
          </div>
        </div>
        {score == null
          ? <Badge tone="unknown">no estimate</Badge>
          : <Badge band={a.risk.band} />}
      </div>

      <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px 12px" }}>
        <Stat label="Family" value={FAMILY_LABEL[a.family] ?? a.family} />
        <Stat label="Commissioned" value={a.commissioned?.slice(0, 7)} />
        <Stat label={isUtility ? "Planned time" : "Ideal cycle"} value={isUtility ? `${a.planned_min_per_shift} min/shift` : `${a.ideal_cycle_s}s/pc`} />
        <Stat label="Downtime cost" value={`${inr(a.downtime_cost_per_hour_inr)}/h`} tone="var(--amber)" />
      </div>

      <div className="hr-soft" />
      <div className="row between">
        <span className="tiny faint">
          {score == null ? "Not enough history for a risk estimate" : `48 h failure risk ${pct(score, 0)}`}
        </span>
        <span className="tiny" style={{ color: "var(--blue-2)" }}>open →</span>
      </div>
      {score != null && <Meter value={score} color={
        a.risk.band === "critical" ? "var(--red)" : a.risk.band === "high" ? "var(--amber)" : "var(--green)"
      } height={4} />}
    </Link>
  );
}

function Stat({ label, value, tone }) {
  return (
    <div>
      <div className="tiny faint">{label}</div>
      <div className="small mono" style={{ color: tone || "var(--text-2)" }}>{value ?? "—"}</div>
    </div>
  );
}
