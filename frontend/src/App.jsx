import { NavLink, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { useFetch, Badge, Loading, ErrorBox } from "./ui.jsx";
import { api } from "./api.js";

import Overview from "./pages/Overview.jsx";
import Assets from "./pages/Assets.jsx";
import AssetDetail from "./pages/AssetDetail.jsx";
import Alerts from "./pages/Alerts.jsx";
import DataRoom from "./pages/DataRoom.jsx";
import Scenarios from "./pages/Scenarios.jsx";
import Models from "./pages/Models.jsx";
import Trust from "./pages/Trust.jsx";

const NAV = [
  { group: "Operations" },
  { to: "/", label: "Plant overview", icon: "▤", end: true },
  { to: "/assets", label: "Assets", icon: "⛭" },
  { to: "/alerts", label: "Alerts & work", icon: "◈", countKey: "alerts" },
  { group: "Decide" },
  { to: "/scenarios", label: "Scenario lab", icon: "◑" },
  { to: "/models", label: "Models", icon: "⌁" },
  { group: "Evidence" },
  { to: "/data-room", label: "Data room", icon: "⇪" },
  { to: "/trust", label: "Trust & audit", icon: "◎" },
];

function Sidebar({ alertCount }) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.1" strokeLinecap="round">
            <path d="M5 19V5h6.5a4 4 0 0 1 0 8H5m10 6V5h4a4 4 0 0 1 0 8h-4" />
          </svg>
        </div>
        <div>
          <div className="brand-name">AdaptTwin</div>
          <div className="brand-sub">Operations Twin</div>
        </div>
      </div>

      {NAV.map((n, i) =>
        n.group ? (
          <div className="nav-label eyebrow" key={i}>{n.group}</div>
        ) : (
          <nav className="nav" key={n.to}>
            <NavLink to={n.to} end={n.end}
              className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
              <span className="ico">{n.icon}</span>
              {n.label}
              {n.countKey === "alerts" && alertCount > 0 && <span className="nav-count">{alertCount}</span>}
            </NavLink>
          </nav>
        )
      )}

      <div className="side-foot">
        <div className="row" style={{ gap: 8 }}>
          <div style={{
            width: 28, height: 28, borderRadius: 8, background: "var(--panel-3)",
            display: "grid", placeItems: "center", fontSize: 12, fontWeight: 700, color: "var(--blue-2)",
          }}>SP</div>
          <div style={{ lineHeight: 1.25 }}>
            <div style={{ fontSize: ".78rem", fontWeight: 600 }}>S. Pawar</div>
            <div className="tiny faint">Plant manager</div>
          </div>
        </div>
        <div className="tiny faint" style={{ lineHeight: 1.4 }}>
          Chakan MIDC, Pune
          <br />Tier-2 automotive
        </div>
      </div>
    </aside>
  );
}

function Topbar() {
  const loc = useLocation();
  const parts = loc.pathname.split("/").filter(Boolean);
  const plant = useFetch(api.plant, []);
  const p = plant.data?.plant;
  return (
    <header className="topbar">
      <div className="crumbs">
        <span>{p?.name ?? "Plant"}</span>
        <span>/</span>
        {parts.length === 0 && <b>Overview</b>}
        {parts.length > 0 && <span style={{ textTransform: "capitalize" }}>{parts[0].replace("-", " ")}</span>}
        {parts.length > 1 && <><span>/</span><b className="mono">{parts[1]}</b></>}
      </div>
      <div className="spacer" />
      <div className="row" style={{ gap: 10 }}>
        <span className="tiny faint mono">
          {p ? `${p.window_start} → ${p.window_end}` : ""}
        </span>
        <span className="badge violet" title="Record provenance">
          <span className="dot pulse" />
          {p?.provenance === "seeded_plant_simulator" ? "Simulated records" : "Imported records"}
        </span>
      </div>
    </header>
  );
}

function AlertCount() {
  const { data } = useFetch(() => api.alerts("open"), []);
  return <Sidebar alertCount={Array.isArray(data) ? data.length : 0} />;
}

function AssetRoute() {
  const { code } = useParams();
  return <AssetDetail code={code} />;
}

export default function App() {
  return (
    <div className="shell">
      <AlertCount />
      <div className="main">
        <Topbar />
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/assets" element={<Assets />} />
          <Route path="/assets/:code" element={<AssetRoute />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/scenarios" element={<Scenarios />} />
          <Route path="/models" element={<Models />} />
          <Route path="/data-room" element={<DataRoom />} />
          <Route path="/trust" element={<Trust />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
    </div>
  );
}
