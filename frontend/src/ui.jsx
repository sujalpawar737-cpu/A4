import { useEffect, useState } from "react";

/* ------------------------------------------------------------------ formatting */
export const pct = (v, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);
export const num = (v, d = 0) =>
  v == null ? "—" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
export const inr = (v) => {
  if (v == null) return "—";
  if (Math.abs(v) >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`;
  if (Math.abs(v) >= 1e5) return `₹${(v / 1e5).toFixed(2)} L`;
  return `₹${num(v)}`;
};
export const hours = (m) => (m == null ? "—" : `${(m / 60).toFixed(1)} h`);
export const mins = (m) => (m == null ? "—" : `${num(m)} min`);
export const dateShort = (s) =>
  s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "—";
export const dateTime = (s) =>
  s ? new Date(s).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
export const ago = (s) => {
  if (!s) return "—";
  const d = (Date.now() - new Date(s).getTime()) / 1000;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)}m ago`;
  if (d < 86400) return `${Math.floor(d / 3600)}h ago`;
  return `${Math.floor(d / 86400)}d ago`;
};

export const BAND_LABEL = { critical: "Act now", high: "High", watch: "Watch", healthy: "Normal", unknown: "No estimate" };
export const REASON_LABEL = {
  breakdown: "Breakdown", tool_change: "Tool change", setup: "Setup", material_wait: "Material wait",
  no_operator: "No operator", quality_hold: "Quality hold", planned_pm: "Planned PM",
  power: "Power", repair: "Repair", inspection: "Inspection",
};
export const REASON_COLOR = {
  breakdown: "#f45b69", tool_change: "#f2a33c", setup: "#a78bfa", material_wait: "#3b8ffb",
  no_operator: "#6c7f9c", quality_hold: "#2dd4bf", planned_pm: "#35d18b", power: "#8b5cf6",
};

/* ------------------------------------------------------------------ primitives */
export function Badge({ band, children, tone }) {
  const cls = tone || band || "neutral";
  return <span className={`badge ${cls}`}>{children ?? BAND_LABEL[band] ?? band}</span>;
}

export function Kpi({ label, value, unit, foot, tone, children }) {
  return (
    <div className="card pad-sm kpi">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value" style={tone ? { color: tone } : undefined}>
        {value}
        {unit && <span className="kpi-unit">{unit}</span>}
      </div>
      {foot && <div className="kpi-foot">{foot}</div>}
      {children}
    </div>
  );
}

export function Meter({ value, max = 1, color = "var(--blue)", height }) {
  const w = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="meter" style={height ? { height } : undefined}>
      <span style={{ width: `${w}%`, background: color }} />
    </div>
  );
}

export function Spark({ values, color = "var(--blue)", height = 30 }) {
  if (!values?.length) return null;
  const min = Math.min(...values), max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1 || 1)) * 100},${100 - ((v - min) / span) * 100}`);
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" style={{ width: "100%", height, display: "block" }}>
      <polyline points={pts.join(" ")} fill="none" stroke={color} strokeWidth="2.5"
        vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Note({ kind = "info", children }) {
  const cls = kind === "warn" ? "note warn" : kind === "danger" ? "note danger" : kind === "ok" ? "note ok" : "note";
  const icon = kind === "warn" ? "!" : kind === "danger" ? "✕" : kind === "ok" ? "✓" : "i";
  return (
    <div className={cls}>
      <span style={{
        flex: "none", width: 16, height: 16, borderRadius: "50%", display: "grid", placeItems: "center",
        fontSize: 10, fontWeight: 800, border: "1px solid currentColor", marginTop: 1,
      }}>{icon}</span>
      <div>{children}</div>
    </div>
  );
}

export function Modal({ title, onClose, children, footer }) {
  useEffect(() => {
    const h = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="modal-back" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="row between" style={{ marginBottom: 14 }}>
          <h2>{title}</h2>
          <button className="btn sm ghost" onClick={onClose}>Esc</button>
        </div>
        {children}
        {footer && <div className="row" style={{ justifyContent: "flex-end", marginTop: 16 }}>{footer}</div>}
      </div>
    </div>
  );
}

export function Empty({ children }) { return <div className="empty">{children}</div>; }

export function Loading({ label = "Loading" }) {
  return (
    <div className="col" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 8, color: "var(--text-3)", fontSize: ".8rem" }}>
        <svg className="spin" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
          <path d="M12 2a10 10 0 0 1 10 10" strokeLinecap="round" />
        </svg>
        {label}…
      </div>
      <div className="skeleton" style={{ height: 68 }} />
      <div className="skeleton" style={{ height: 120 }} />
    </div>
  );
}

export function ErrorBox({ error, onRetry }) {
  return (
    <div className="note danger" style={{ alignItems: "flex-start" }}>
      <div>
        <b>Could not load this view.</b>
        <div style={{ marginTop: 3, opacity: 0.9 }}>{String(error?.message || error)}</div>
        <div style={{ marginTop: 6, opacity: 0.8, fontSize: ".75rem" }}>
          If the API is not running, start it with <code className="mono">npm run backend</code>.
        </div>
        {onRetry && <button className="btn sm" style={{ marginTop: 8 }} onClick={onRetry}>Try again</button>}
      </div>
    </div>
  );
}

/** Hook: fetch with loading + error + manual refetch. */
export function useFetch(fn, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: null });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    Promise.resolve()
      .then(fn)
      .then((data) => alive && setState({ data, loading: false, error: null }))
      .catch((error) => alive && setState({ data: null, loading: false, error }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, refetch: () => setTick((t) => t + 1) };
}

/** Small explanation dot: makes a metric's meaning discoverable, not assumed. */
export function Hint({ text }) {
  return <span className="tooltip" data-tip={text}>?</span>;
}
