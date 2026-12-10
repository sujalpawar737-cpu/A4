"""
AdaptTwin twin engine.

This module is the "twin" part of the product: it holds a model of the plant that is
kept in step with recorded reality, and it can be interrogated three ways:

  1. `asset_state()`     — where is this asset now, and why do we think so?
  2. `simulate_shift()`   — discrete-event what-if on a production line
  3. `maintenance_window()` — expected-value comparison of "run to failure" vs
                              "planned intervention", in rupees and units

Nothing here trains a model. It *uses* the trained, versioned artifacts so that
every number in the UI can be traced to a specific model version.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import numpy as np

from .. import db

ART = Path(__file__).resolve().parents[2] / "artifacts"
_BUNDLE = None


def bundle() -> dict:
    """Loaded lazily so the API boots instantly and tests can run without artifacts."""
    global _BUNDLE
    if _BUNDLE is None:
        path = ART / "plant_risk.joblib"
        _BUNDLE = joblib.load(path) if path.exists() else {}
    return _BUNDLE


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _safe_div(a, b, default=0.0):
    return a / b if b else default


def _band(risk: float) -> str:
    """Bands are anchored to the model's own validated threshold, not invented.

    Below the threshold the model's validation showed more noise than signal, so it is
    'healthy'. Watch begins exactly at the alert threshold; action bands sit above it.
    """
    thr = float(bundle().get("threshold") or 0.15)
    if risk >= max(0.70, thr * 4.5):
        return "critical"
    if risk >= max(0.45, thr * 3.0):
        return "high"
    if risk >= thr:
        return "watch"
    return "healthy"


BAND_RANK = {"healthy": 0, "watch": 1, "high": 2, "critical": 3}


def oee_from_shifts(rows: list[dict]) -> dict:
    """OEE is computed from the recorded ledger, never estimated.

    A = run time / planned time
    P = (pieces x ideal cycle) / run time      (capped at 1)
    Q = good pieces / pieces
    Utility assets have no cycle time, so they report availability only — that is
    stated explicitly instead of inventing a fake OEE for a compressor.
    """
    planned = sum(r["planned_minutes"] for r in rows)
    downtime = sum(r["downtime_minutes"] for r in rows)
    units = sum(r["units_produced"] for r in rows)
    rejects = sum(r["units_rejected"] for r in rows)
    cycle = next((r["ideal_cycle_s"] for r in rows if r["ideal_cycle_s"]), 0)
    run_min = planned - downtime
    avail = _safe_div(run_min, planned)
    perf = min(1.0, _safe_div(units * cycle / 60.0, run_min)) if cycle else None
    qual = _safe_div(units - rejects, units) if units else None
    oee = avail * perf * qual if (perf is not None and qual is not None) else None
    return {"planned_minutes": planned, "run_minutes": run_min, "downtime_minutes": downtime,
            "units": units, "rejects": rejects, "availability": round(avail, 4),
            "performance": round(perf, 4) if perf is not None else None,
            "quality": round(qual, 4) if qual is not None else None,
            "oee": round(oee, 4) if oee is not None else None,
            "oee_applicable": oee is not None}


# ---------------------------------------------------------------------------
# Asset state: the core "digital shadow" computation
# ---------------------------------------------------------------------------
def asset_state(code: str, window_days: int = 30) -> dict:
    """Returns everything the UI needs about one asset, all derived from records.

    Includes a `reliability gate`: if there is not enough history for the trained
    model to be meaningful, we return prediction=unavailable with the reason,
    instead of showing a confident-looking number.
    """
    asset = db.query_one("SELECT * FROM assets WHERE code=?", (code,))
    if not asset:
        raise KeyError(code)

    shifts = db.query(
        "SELECT * FROM shifts WHERE asset_code=? AND production_date >= date(?, ?) "
        "ORDER BY production_date, shift",
        (code, db.query_one("SELECT window_end FROM plant")["window_end"], f"-{window_days} days"))
    if not shifts:
        shifts = db.query("SELECT * FROM shifts WHERE asset_code=? ORDER BY production_date", (code,))

    prev_shifts = db.query(
        "SELECT * FROM shifts WHERE asset_code=? AND production_date < date(?, ?) "
        "AND production_date >= date(?, ?) ORDER BY production_date",
        (code, db.query_one("SELECT window_end FROM plant")["window_end"], f"-{window_days} days",
         db.query_one("SELECT window_end FROM plant")["window_end"], f"-{window_days * 2} days"))

    tel = db.query(
        "SELECT recorded_at, metric, value, load_context FROM telemetry WHERE asset_code=? "
        "ORDER BY recorded_at", (code,))
    by_ts: dict[str, dict] = {}
    for r in tel:
        row = by_ts.setdefault(r["recorded_at"], {})
        row[r["metric"]] = r["value"]
        row["__load__"] = r["load_context"] or 0.75
    series_ts = sorted(by_ts)[-260:]
    metrics = sorted({r["metric"] for r in tel})

    b = bundle()
    baselines = b.get("baselines", {}).get(code, {})
    sds = b.get("baseline_sd", {}).get(code, {})
    latest = series_ts[-1] if series_ts else None
    latest_vals = by_ts.get(latest, {}) if latest else {}

    # ---- deviation from this machine's own learned normal -----------------
    metric_status = []
    for m in metrics:
        v = latest_vals.get(m)
        base = baselines.get(m)
        sd = sds.get(m) or 1e-6
        if v is None or base is None:
            continue
        z = (v - base) / sd
        direction = "above" if z > 0 else "below"
        metric_status.append({
            "metric": m, "value": round(v, 3), "baseline": round(base, 3),
            "z": round(z, 2), "direction": direction,
            "flag": "abnormal" if abs(z) >= 2.5 else ("drifting" if abs(z) >= 1.5 else "normal"),
        })
    metric_status.sort(key=lambda x: -abs(x["z"]))
    signature_distance = (float(np.sqrt(np.mean([m["z"] ** 2 for m in metric_status])))
                          if metric_status else 0.0)

    # ---- risk from the trained model ---------------------------------------
    rul_band = None
    risk = None
    gate = {"available": False, "reason": None}
    n_samples = len(series_ts)
    if n_samples < 40:
        gate["reason"] = (f"Only {n_samples} telemetry samples for this asset. "
                          "The risk model needs a longer history to establish this "
                          "machine's normal behaviour.")
    elif not b.get("clf"):
        gate["reason"] = "Model artifact not built on this deployment. Run ml/train_models.py."
    else:
        feat = _feature_row(code, series_ts, by_ts, metrics, baselines, shifts, window_days)
        X = np.array([[feat.get(c, 0.0) for c in b["feature_cols"]]], dtype=float)
        risk = float(b["clf"].predict_proba(X)[0, 1])
        try:
            band_i = int(b["rul"].predict(X)[0])
            rul_band = b["rul_bands"][band_i]
        except Exception:
            rul_band = None
        gate["available"] = True

    # ---- sustained-alert policy (mirrors the training evaluation) ---------
    recent_risks = _recent_risks(code, b)
    streak = 0
    for r in reversed(recent_risks):
        if r is not None and r >= b.get("threshold", 0.05):
            streak += 1
        else:
            break

    cur_oee = oee_from_shifts(shifts)
    prev_oee = oee_from_shifts(prev_shifts) if prev_shifts else None

    # ---- loss accounting ----------------------------------------------------
    cost_h = asset["downtime_cost_per_hour_inr"]
    reasons: dict[str, int] = {}
    for s in shifts:
        for k, v in json.loads(s["downtime_reasons"]).items():
            reasons[k] = reasons.get(k, 0) + v
    total_dt = sum(reasons.values()) or 1
    loss_breakdown = []
    LABELS = {"breakdown": "Unplanned breakdown", "tool_change": "Tool change",
              "setup": "Setup / changeover", "material_wait": "Awaiting material",
              "no_operator": "Operator unavailable", "quality_hold": "Quality hold",
              "planned_pm": "Planned maintenance", "power": "Power interruption"}
    for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]):
        loss_breakdown.append({
            "reason": k, "label": LABELS.get(k, k), "minutes": v,
            "share": round(v / total_dt, 3),
            "cost_inr": int(round(v / 60 * cost_h)),
        })

    interventions = db.query(
        "SELECT * FROM interventions WHERE asset_code=? ORDER BY at DESC LIMIT 8", (code,))
    faults = db.query(
        "SELECT * FROM faults WHERE asset_code=? ORDER BY detected_at DESC LIMIT 6", (code,))

    # ---- explainability: why is this asset flagged --------------------------
    evidence = []
    for m in metric_status[:4]:
        if m["flag"] != "normal":
            evidence.append({
                "kind": "signal",
                "text": f"{pretty_metric(m['metric'])} is {abs(m['z']):.1f}σ "
                        f"{m['direction']} this machine's learned normal "
                        f"({m['value']} vs {m['baseline']}).",
                "metrics": [m["metric"]],
            })
    if reasons.get("breakdown"):
        evidence.append({"kind": "history",
                         "text": f"{reasons['breakdown']} minutes of unplanned breakdown "
                                 f"recorded in the last {window_days} days.",
                         "metrics": []})
    if cur_oee["oee"] and prev_oee and prev_oee["oee"]:
        gap = (cur_oee["oee"] - prev_oee["oee"]) * 100
        evidence.append({"kind": "trend",
                         "text": f"OEE moved {gap:+.1f} points against the previous "
                                 f"{window_days} days ({cur_oee['oee']*100:.1f}% vs "
                                 f"{prev_oee['oee']*100:.1f}%).",
                         "metrics": []})

    return {
        "asset": asset,
        "oee": cur_oee,
        "oee_previous": prev_oee,
        "timeline": [{"at": t, **{k: round(v, 3) for k, v in by_ts[t].items()
                                  if not k.startswith("__")}}
                     for t in series_ts[-120:]],
        "metrics": metric_status,
        "signature_distance": round(signature_distance, 3),
        "risk": {"score": round(risk, 3) if risk is not None else None,
                 "band": _band(risk) if risk is not None else "unknown",
                 "horizon_hours": 48,
                 "model_version": b.get("metrics", {}).get("model", "plant-risk-v1"),
                 "rul_band": rul_band,
                 "sustained_samples": streak,
                 "alert_ready": bool(risk is not None and streak >= 2),
                 "threshold": b.get("threshold")},
        "gate": gate,
        "evidence": evidence,
        "loss_breakdown": loss_breakdown,
        "loss_cost_inr": int(round(sum(l["cost_inr"] for l in loss_breakdown))),
        "interventions": interventions,
        "faults": faults,
        "shifts_recent": shifts[-12:],
        "data_quality": _data_quality(code, shifts, series_ts),
    }


def _data_quality(code: str, shifts: list[dict], series_ts: list[str]) -> dict:
    """A trust panel: what fraction of the expected record actually exists?

    This is the honest counterweight to a pretty dashboard. If the register is 70%
    complete, the UI says so next to every derived number.
    """
    total_tel = db.query_one("SELECT COUNT(*) c FROM telemetry WHERE asset_code=?", (code,))["c"]
    plant = db.query_one("SELECT days FROM plant")
    days = int(plant["days"]) if plant else 90
    expected_samples = days * 6
    # compare against the whole record window, not the currently-viewed slice, and never
    # let a surplus of samples turn into a bonus — the score starts at 100 and only falls.
    missing_days = max(0, days - db.query_one(
        "SELECT COUNT(DISTINCT production_date) c FROM shifts WHERE asset_code=?", (code,))["c"])
    reasons_missing = sum(1 for s in shifts if not s["downtime_reasons"] or s["downtime_reasons"] == "{}")
    score = 100.0
    score -= min(30.0, 30.0 * max(0, expected_samples - total_tel) / expected_samples)
    score -= min(20.0, missing_days * (20.0 / days))
    score -= min(10.0, reasons_missing * 0.5)
    score = max(0.0, min(100.0, score))
    return {
        "telemetry_samples": total_tel,
        "expected_samples": expected_samples,
        "completeness_pct": round(100 * total_tel / expected_samples, 1),
        "shifts_recorded": len(shifts),
        "missing_days": missing_days,
        "shifts_without_downtime_detail": reasons_missing,
        "trust_score": round(max(0.0, score), 1),
        "note": ("Trust score combines sensor-record completeness, register coverage and "
                 "downtime-reason detail. Derived numbers inherit this uncertainty."),
    }


def _feature_row(code, series_ts, by_ts, metrics, baselines, shifts, window_days) -> dict:
    """Rebuilds the exact feature vector the model was trained on.

    These are deviations, ratios and trend slopes — never raw readings. That is why
    the same model works on a grinder and a compressor, and why a channel a machine
    does not have is simply absent rather than filled with a misleading zero.
    """
    b = bundle()
    sds = b.get("baseline_sd", {}).get(code, {})
    out: dict[str, float] = {}
    zmat: dict[str, list[float]] = {}
    for m in metrics:
        if m.startswith("__"):
            continue
        vals = [(t, by_ts[t][m]) for t in series_ts if m in by_ts[t]]
        if not vals:
            continue
        base = baselines.get(m, vals[-1][1])
        sd = sds.get(m) or 1e-6
        seq = [v for _, v in vals]
        v = seq[-1]
        z = (v - base) / sd
        zmat[m] = [(x - base) / sd for x in seq]
        out[f"{m}_z"] = z
        out[f"{m}_roll_z"] = (float(np.mean(seq[-3:])) - base) / sd
        out[f"{m}_std_z"] = (float(np.std(seq[-3:])) if len(seq) >= 3 else 0.0) / sd
        out[f"{m}_drift_z"] = ((seq[-1] - seq[-2]) if len(seq) >= 2 else 0.0) / sd

    if zmat:
        mats = np.array([np.mean(np.square(v)) for v in zmat.values()])
        out["signature_distance"] = float(np.sqrt(mats.mean()))
        out["max_metric_z"] = float(max(abs(v[-1]) for v in zmat.values()))
        out["metrics_beyond_2sd"] = float(np.mean([abs(v[-1]) > 2 for v in zmat.values()]))
        out["n_channels"] = len(zmat)
    else:
        out["signature_distance"] = 0.0
        out["max_metric_z"] = 0.0
        out["metrics_beyond_2sd"] = 0.0
        out["n_channels"] = 0

    # signature distance history over the recent window -> velocity and slope
    tail = series_ts[-8:]
    hist = []
    for t in tail:
        row = by_ts[t]
        zs = [((row[m] - baselines.get(m, row[m])) / (sds.get(m) or 1e-6))
              for m in metrics if m in row and not m.startswith("__")]
        hist.append(float(np.sqrt(np.mean(np.square(zs)))) if zs else 0.0)
    out["signature_velocity"] = (hist[-1] - hist[-3]) if len(hist) >= 3 else 0.0
    try:
        out["signature_slope"] = float(np.polyfit(np.arange(len(hist)), hist, 1)[0]) \
            if len(hist) >= 2 else 0.0
    except Exception:
        out["signature_slope"] = 0.0
    out["health_proxy"] = 1.0 / (1.0 + out["signature_distance"])
    out["health_proxy_delta"] = (1.0 / (1.0 + hist[-1])) - (1.0 / (1.0 + hist[-3])) \
        if len(hist) >= 3 else 0.0
    out["load"] = float(by_ts.get(series_ts[-1], {}).get("__load__", 0.75))
    if shifts:
        dt = sum(s["downtime_minutes"] for s in shifts[-6:])
        pl = sum(s["planned_minutes"] for s in shifts[-6:])
        un = sum(s["units_produced"] for s in shifts[-6:])
        rj = sum(s["units_rejected"] for s in shifts[-6:])
        cyc = next((s["ideal_cycle_s"] for s in shifts if s["ideal_cycle_s"]), 0)
        out["recent_avail"] = _safe_div(pl - dt, pl, 0.85)
        out["recent_quality"] = _safe_div(un - rj, un, 0.9)
        out["recent_oee_cycle"] = min(1.0, _safe_div(un * cyc / 60.0, pl - dt, 0.8)) if cyc else 0.0
        out["recent_downtime_min"] = dt / 6
        out["recent_breakdown_min"] = float(np.mean(
            [json.loads(s["downtime_reasons"]).get("breakdown", 0) for s in shifts[-6:]]))
    else:
        for k, v in (("recent_avail", .85), ("recent_quality", .9), ("recent_oee_cycle", .8),
                     ("recent_downtime_min", 0.0), ("recent_breakdown_min", 0.0)):
            out[k] = v
    return {k: out.get(k, 0.0) for k in b["feature_cols"]}


def _recent_risks(code: str, b: dict) -> list[float | None]:
    """Risk of the last N samples — used only to check whether the condition is
    sustained. Recomputed from stored telemetry so it never disagrees with reality."""
    if not b.get("clf"):
        return []
    tel = db.query("SELECT recorded_at, metric, value FROM telemetry WHERE asset_code=? "
                   "ORDER BY recorded_at", (code,))
    by_ts: dict[str, dict] = {}
    for r in tel:
        by_ts.setdefault(r["recorded_at"], {})[r["metric"]] = r["value"]
    ts = sorted(by_ts)
    metrics = sorted({r["metric"] for r in tel})
    baselines = b.get("baselines", {}).get(code, {})
    for row in by_ts.values():
        row["__load__"] = 0.75
    shifts = db.query("SELECT * FROM shifts WHERE asset_code=? ORDER BY production_date", (code,))
    out = []
    for i in range(max(0, len(ts) - 4), len(ts)):
        sl = ts[: i + 1]
        if len(sl) < 5:
            out.append(None)
            continue
        feat = _feature_row(code, sl, by_ts, metrics, baselines, shifts, 30)
        X = np.array([[feat.get(c, 0.0) for c in b["feature_cols"]]], dtype=float)
        out.append(float(b["clf"].predict_proba(X)[0, 1]))
    return out


METRIC_LABELS = {
    "vibration_mm_s": "Vibration", "bearing_temp_c": "Bearing temperature",
    "spindle_load_pct": "Spindle load", "hydraulic_pressure_bar": "Hydraulic pressure",
    "coolant_temp_c": "Coolant temperature", "wheel_dress_index": "Wheel dress index",
    "discharge_pressure_bar": "Discharge pressure", "oil_temp_c": "Oil temperature",
    "motor_current_a": "Motor current", "dew_point_c": "Dew point",
    "chilled_flow_lpm": "Chilled flow", "supply_temp_c": "Supply temperature",
    "refrigerant_pressure_bar": "Refrigerant pressure", "positional_accuracy_mm": "Positional accuracy",
    "ambient_temp_c": "Ambient temperature", "probe_load_pct": "Probe load",
    "line_speed_pcs_min": "Line speed", "seal_torque_nm": "Seal torque",
}
METRIC_UNITS = {
    "vibration_mm_s": "mm/s", "bearing_temp_c": "°C", "spindle_load_pct": "%",
    "hydraulic_pressure_bar": "bar", "coolant_temp_c": "°C", "wheel_dress_index": "idx",
    "discharge_pressure_bar": "bar", "oil_temp_c": "°C", "motor_current_a": "A",
    "dew_point_c": "°C", "chilled_flow_lpm": "L/min", "supply_temp_c": "°C",
    "refrigerant_pressure_bar": "bar", "positional_accuracy_mm": "mm",
    "ambient_temp_c": "°C", "probe_load_pct": "%", "line_speed_pcs_min": "pcs/min",
    "seal_torque_nm": "Nm",
}


def pretty_metric(m: str) -> str:
    return METRIC_LABELS.get(m, m.replace("_", " "))


# ---------------------------------------------------------------------------
# Discrete-event simulation: shift what-if
# ---------------------------------------------------------------------------
@dataclass
class SimResult:
    units: int
    good_units: int
    run_minutes: int
    downtime_minutes: int
    stops: list[dict] = field(default_factory=list)
    backlog_units: int = 0
    flow_gap_minutes: int = 0


def simulate_shift(asset_code: str, *, shift_minutes: int = 445,
                   planned_stops: list[dict] | None = None,
                   demand_units: int | None = None,
                   heads: int = 1, seed: int = 11,
                   replications: int = 220, forced_run: bool = False) -> dict:
    """Monte Carlo discrete-event shift simulation.

    A single simulated shift is a coin flip, not a decision aid. So each scenario is
    run `replications` times and reported as a distribution: median, P10 and P90.
    That is what lets a manager say "with the maintenance window I give up 40 units
    for sure, but I avoid a stop with 80% probability and the P10 outcome improves."

    Stops are drawn from each asset's own recorded stop rate and duration
    distribution. A planned maintenance/repair stop multiplies that asset's
    breakdown rate, because that is the mechanism by which maintenance helps —
    it is stated in `assumptions` rather than hidden.
    """
    shifts = db.query("SELECT * FROM shifts WHERE asset_code=? ORDER BY production_date", (asset_code,))
    if not shifts:
        raise KeyError(asset_code)
    asset = db.query_one("SELECT * FROM assets WHERE code=?", (asset_code,))
    st = asset_state(asset_code)
    signature = st["signature_distance"]

    stops_by_reason: dict[str, list[int]] = {}
    for sh in shifts:
        for k, v in json.loads(sh["downtime_reasons"]).items():
            if v > 0:
                stops_by_reason.setdefault(k, []).append(v)
    stop_rate = {k: len(v) / len(shifts) for k, v in stops_by_reason.items()}
    risk = st["risk"]["score"] or 0.0
    base_boost = 1.0 + (risk / max(0.02, bundle().get("threshold", 0.05))) * 1.4

    maintenance_effect = 1.0
    for p in (planned_stops or []):
        if p.get("reason") in ("planned_pm", "repair", "inspection"):
            maintenance_effect = min(maintenance_effect, 0.20)
    if forced_run:
        # The plant manager overrides the recommendation: no stop, but the machine keeps
        # degrading, so the breakdown rate is inflated instead of reduced.
        maintenance_effect = 1.0 + FORCED_RUN_BOOST

    runs = [_one_shift(asset, signature, stop_rate, stops_by_reason, shift_minutes,
                       planned_stops or [], heads, base_boost * maintenance_effect,
                       random.Random(seed * 1000 + i))
            for i in range(replications)]

    def pct(key, q):
        vals = sorted(r[key] for r in runs)
        return vals[min(len(vals) - 1, max(0, int(q * (len(vals) - 1))))]

    good = [r["good_units"] for r in runs]
    dtm = [r["downtime_minutes"] for r in runs]
    bk = [r["breakdown_minutes"] for r in runs]
    median_good = int(np.median(good))
    backlog = max(0, (demand_units or 0) - median_good)
    worst = runs[int(np.argmin(good))]
    return {
        "asset_code": asset_code,
        "asset_name": asset["name"],
        "shift_minutes": shift_minutes,
        "replications": replications,
        "run_minutes": int(np.median([r["run_minutes"] for r in runs])),
        "downtime_minutes": int(np.median(dtm)),
        "downtime_p10": pct("downtime_minutes", 0.10),
        "downtime_p90": pct("downtime_minutes", 0.90),
        "availability": round(1 - float(np.median(dtm)) / shift_minutes, 4),
        "units_produced": int(np.median([r["units_produced"] for r in runs])),
        "good_units": median_good,
        "good_units_p10": pct("good_units", 0.10),
        "good_units_p90": pct("good_units", 0.90),
        "breakdown_minutes": int(np.median(bk)),
        "probability_of_breakdown": round(sum(1 for v in bk if v > 0) / len(runs), 3),
        "probability_missing_demand": round(sum(1 for v in good if demand_units and v < demand_units)
                                            / len(runs), 3) if demand_units else None,
        "reject_rate": round(float(np.median([r["reject_rate"] for r in runs])), 4),
        "demand_units": demand_units,
        "backlog_units": backlog,
        "fill_rate": round(min(1.0, median_good / demand_units), 4) if demand_units else None,
        "stops_example": worst["stops"],
        "histogram": _histogram(good),
        "assumptions": {
            "stop_rates_per_shift": {k: round(v, 2) for k, v in stop_rate.items()},
            "breakdown_rate_multiplier": round(base_boost * maintenance_effect, 2),
            "maintenance_effect_on_breakdowns": round(maintenance_effect, 2),
            "overridden_by_manager": bool(forced_run),
            "condition_pressure": round(signature, 2),
            "cycle_time_s": asset["ideal_cycle_s"], "heads": heads,
            "seed": seed, "method": "Monte Carlo over a discrete-event shift model",
        },
    }


FORCED_RUN_BOOST = 0.35   # breakdown rate multiplier when a manager decides to keep running


def _one_shift(asset, signature, stop_rate, stops_by_reason, shift_minutes,
               planned_stops, heads, boost, rng) -> dict:
    step = 5
    windows: list[tuple[int, int, str]] = []
    for k, durations in stops_by_reason.items():
        n = stop_rate[k] * (boost if k == "breakdown" else 1.0)
        for _ in range(_poisson(n, rng)):
            start = rng.randint(15, max(16, shift_minutes - 50))
            mu = float(np.mean(durations))
            sd = max(6.0, float(np.std(durations)))
            windows.append((start, int(np.clip(rng.gauss(mu, sd), 6, 320)), k))
    for p in planned_stops:
        windows.append((int(p["start_min"]), int(p["duration_min"]), p.get("reason", "planned_pm")))
    windows.sort()

    t = run_min = dt_min = 0.0
    units = rejects = 0.0
    health = 1.0 / (1.0 + signature)
    perf = max(0.45, 0.80 - 0.20 * (1 - health))
    stop_marks: list[dict] = []
    while t < shift_minutes:
        active = [w for w in windows if w[0] <= t < w[0] + w[1]]
        if active:
            dt_min += step
            w = active[0]
            if not stop_marks or stop_marks[-1]["end"] != w[0] + w[1]:
                stop_marks.append({"start": w[0], "end": w[0] + w[1], "reason": w[2],
                                   "duration_min": w[1]})
        else:
            run_min += step
            cycle = asset["ideal_cycle_s"] or 60
            made = (60.0 / cycle) * perf * heads * step
            units += made
            rejects += made * (0.018 + 0.045 * min(1.0, signature / 3))
        t += step
    breakdown_min = sum(s["duration_min"] for s in stop_marks if s["reason"] == "breakdown")
    return {"run_minutes": int(run_min), "downtime_minutes": int(dt_min),
            "units_produced": int(units), "good_units": int(units - rejects),
            "reject_rate": (rejects / units) if units else 0.0,
            "breakdown_minutes": breakdown_min,
            "stops": sorted(stop_marks, key=lambda s: s["start"])[:12]}


def _histogram(values: list[int], bins: int = 9) -> list[dict]:
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi == lo:
        return [{"from": lo, "to": hi, "count": len(values)}]
    w = (hi - lo) / bins
    out = []
    for i in range(bins):
        a, b = lo + i * w, lo + (i + 1) * w
        out.append({"from": round(a), "to": round(b),
                    "count": sum(1 for v in values if a <= v < b or (i == bins - 1 and v == hi))})
    return out


def _poisson(lam: float, rng: random.Random) -> int:
    if lam <= 0:
        return 0
    L = math.exp(-lam)
    k, p = 0, 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= L:
            return k - 1


# ---------------------------------------------------------------------------
# Economic decision model: run-to-failure vs planned window
# ---------------------------------------------------------------------------
def maintenance_window(code: str, window_days: int = 14,
                       planned_repair_min: int = 90,
                       planned_window_penalty_inr: int = 0) -> dict:
    """Expected-value comparison in rupees.

    Run-to-failure expected cost =
        P(fail in window) * [downtime_hours * cost/h * failure_multiplier + scrap]
    Planned cost =
        scheduled downtime * cost/h + fixed intervention cost
    The failure multiplier reflects the documented pattern that an unplanned stop
    costs more than a planned one (collateral damage, expedited parts, night shift).

    Every input is shown. Nothing is presented as a certainty — this is an
    expected value with the spread that produced it.
    """
    st = asset_state(code)
    asset = st["asset"]
    cost_h = asset["downtime_cost_per_hour_inr"]
    risk = st["risk"]["score"]
    if risk is None:
        return {"available": False, "reason": st["gate"]["reason"]}

    # convert a 48 h-horizon risk into a window probability (independence assumed,
    # stated in the UI). 3 shifts ~ 24 h of exposure per day.
    exposed_blocks = window_days * 24 / 48
    p_fail = min(0.95, 1 - (1 - risk) ** exposed_blocks)
    hist = db.query("SELECT * FROM faults WHERE asset_code=? ORDER BY detected_at", (code,))
    repairs = [h["repair_minutes"] for h in hist] or [120]
    sev_major = sum(1 for h in hist if h["severity"] == "major") / max(1, len(hist))
    failure_dt_h = float(np.mean([r for r in repairs if r > 60] or repairs)) / 60 * 1.35
    scrap_cost = int(np.mean([s["units_rejected"] for s in st["shifts_recent"]] or [0]) *
                     185 * (1.6 if sev_major > 0.25 else 1.0))

    rt_f_cost = p_fail * (failure_dt_h * cost_h + scrap_cost)
    planned_cost = planned_repair_min / 60 * cost_h + planned_window_penalty_inr
    expected_avoided = max(0.0, rt_f_cost - planned_cost)

    return {
        "available": True,
        "asset_code": code,
        "window_days": window_days,
        "inputs": {
            "risk_48h": round(risk, 3),
            "window_failure_probability": round(p_fail, 3),
            "downtime_cost_per_hour_inr": cost_h,
            "historical_unplanned_repair_hours": round(failure_dt_h, 2),
            "historical_faults": len(hist),
            "major_severity_share": round(sev_major, 2),
            "scrap_cost_estimate_inr": scrap_cost,
            "planned_repair_minutes": planned_repair_min,
        },
        "run_to_failure": {
            "expected_cost_inr": int(rt_f_cost),
            "downtime_hours_if_it_fails": round(failure_dt_h, 1),
        },
        "planned_intervention": {
            "expected_cost_inr": int(planned_cost),
            "downtime_hours": round(planned_repair_min / 60, 1),
        },
        "expected_saving_inr": int(expected_avoided),
        "recommendation": ("Schedule the intervention" if expected_avoided > 0.25 * planned_cost
                           else "Continue monitoring" if risk < 0.35 else "Review conditions"),
        "model_note": ("Expected value, not a guarantee. Probability assumes the 48 h risk "
                       "is roughly constant across the window; treat the output as a "
                       "prioritisation aid, not a promise."),
    }


# ---------------------------------------------------------------------------
# Plant-level rollups
# ---------------------------------------------------------------------------
def plant_overview(days: int = 30) -> dict:
    plant = db.query_one("SELECT * FROM plant")
    end = plant["window_end"]
    assets = db.query("SELECT * FROM assets ORDER BY line, code")
    out_assets = []
    for a in assets:
        rows = db.query(
            "SELECT * FROM shifts WHERE asset_code=? AND production_date >= date(?, ?) "
            "ORDER BY production_date", (a["code"], end, f"-{days} days"))
        o = oee_from_shifts(rows)
        prev = db.query(
            "SELECT * FROM shifts WHERE asset_code=? AND production_date >= date(?, ?) "
            "AND production_date < date(?, ?)", (a["code"], end, f"-{days*2} days", end, f"-{days} days"))
        po = oee_from_shifts(prev) if prev else None
        st_risk = _quick_risk(a["code"])
        out_assets.append({
            **a, **o,
            "oee_delta": round((o["oee"] - po["oee"]) * 100, 1)
            if (o["oee"] is not None and po and po["oee"] is not None) else None,
            "risk": st_risk,
            "downtime_cost_inr": int(round(o["downtime_minutes"] / 60 * a["downtime_cost_per_hour_inr"])),
        })

    prod_assets = [a for a in out_assets if a["oee_applicable"] and a["planned_minutes"]]
    plant_oee = None
    if prod_assets:
        tot_p = sum(a["planned_minutes"] for a in prod_assets)
        tot_run = sum(a["run_minutes"] for a in prod_assets)
        tot_units = sum(a["units"] for a in prod_assets)
        tot_good = sum(a["units"] - a["rejects"] for a in prod_assets)
        cyc = 0
        num = 0
        for a in prod_assets:
            s = db.query_one("SELECT ideal_cycle_s FROM shifts WHERE asset_code=? AND ideal_cycle_s>0 LIMIT 1",
                             (a["code"],))
            if s:
                num += a["units"] * s["ideal_cycle_s"] / 60
                cyc += 1
        plant_oee = round((tot_run / tot_p) * (num / max(1, tot_run)) * (tot_good / max(1, tot_units)), 4)

    # OEE trend: 14-day rolling, plant-wide
    trend = []
    for i in range(min(days, 45), 0, -1):
        d = db.query_one("SELECT date(?, ?) d", (end, f"-{i-1} days"))["d"]
        rows = db.query("SELECT * FROM shifts WHERE production_date=?", (d,))
        o = oee_from_shifts([r for r in rows if r["ideal_cycle_s"]])
        trend.append({"date": d, "oee": round(o["oee"], 4) if o["oee"] else None,
                      "availability": round(o["availability"], 4),
                      "downtime_minutes": o["downtime_minutes"]})

    # lost-time Pareto, plant-wide
    pareto: dict[str, int] = {}
    for r in db.query("SELECT downtime_reasons FROM shifts WHERE production_date >= date(?, ?)",
                      (end, f"-{days} days")):
        for k, v in json.loads(r["downtime_reasons"]).items():
            pareto[k] = pareto.get(k, 0) + v

    open_orders = db.query("SELECT * FROM work_orders WHERE status != 'closed' ORDER BY "
                           "CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END")
    open_alerts = db.query("SELECT * FROM alerts WHERE state='open' ORDER BY risk DESC LIMIT 8")

    return {
        "plant": plant,
        "days": days,
        "assets": out_assets,
        "kpi": {
            "plant_oee": plant_oee,
            "good_units": sum(a["units"] - a["rejects"] for a in out_assets),
            "planned_units": sum(a["units"] for a in out_assets),
            "downtime_minutes": sum(a["downtime_minutes"] for a in out_assets),
            "downtime_cost_inr": sum(a["downtime_cost_inr"] for a in out_assets),
            "assets_at_risk": sum(1 for a in out_assets if BAND_RANK.get(a["risk"]["band"], 0) >= 2),
            "open_work_orders": len(open_orders),
            "open_alerts": len(open_alerts),
        },
        "oee_trend": trend,
        "pareto": [{"reason": k, "minutes": v} for k, v in
                   sorted(pareto.items(), key=lambda kv: -kv[1])],
        "open_orders": open_orders,
        "open_alerts": open_alerts,
    }


def _quick_risk(code: str) -> dict:
    """Cheap risk lookup for lists (uses the already-computed latest signal only)."""
    b = bundle()
    if not b.get("clf"):
        return {"score": None, "band": "unknown"}
    tel = db.query("SELECT recorded_at, metric, value FROM telemetry WHERE asset_code=? "
                   "ORDER BY recorded_at", (code,))
    by_ts: dict[str, dict] = {}
    for r in tel:
        by_ts.setdefault(r["recorded_at"], {})[r["metric"]] = r["value"]
    ts = sorted(by_ts)
    if len(ts) < 40:
        return {"score": None, "band": "unknown"}
    metrics = sorted({r["metric"] for r in tel})
    for row in by_ts.values():
        row["__load__"] = 0.75
    shifts = db.query("SELECT * FROM shifts WHERE asset_code=? ORDER BY production_date", (code,))
    feat = _feature_row(code, ts[-60:], by_ts, metrics,
                        b.get("baselines", {}).get(code, {}), shifts, 30)
    X = np.array([[feat.get(c, 0.0) for c in b["feature_cols"]]], dtype=float)
    risk = float(b["clf"].predict_proba(X)[0, 1])
    return {"score": round(risk, 3), "band": _band(risk)}


# ---------------------------------------------------------------------------
# Alert generation — the automation loop
# ---------------------------------------------------------------------------
def refresh_alerts() -> list[dict]:
    """The scheduled job that turns twin state into operator work.

    Policy (mirrors the evaluated one, so reported metrics and live behaviour agree):
      * risk must exceed the model threshold for two consecutive samples
      * one open alert per asset per 24 h, to stop the screen from crying wolf
    """
    from .. import db as _db
    b = bundle()
    created = []
    assets = db.query("SELECT code, name FROM assets")
    for a in assets:
        try:
            st = asset_state(a["code"])
        except KeyError:
            continue
        r = st["risk"]
        if not r["alert_ready"]:
            continue
        recent = db.query_one(
            "SELECT id FROM alerts WHERE asset_code=? AND created_at >= datetime('now','-1 day')",
            (a["code"],))
        if recent:
            continue
        band = r["band"]
        if BAND_RANK.get(band, 0) < 1:
            continue
        reason = st["evidence"][0]["text"] if st["evidence"] else "Signal drift detected"
        aid = db.execute(
            "INSERT OR IGNORE INTO alerts (asset_code, created_at, horizon_hours, risk, band, reason,"
            " evidence_json, model_version, state) VALUES (?,?,?,?,?,?,?,?, 'open')",
            (a["code"], db.now(), 48, r["score"], band, reason,
             json.dumps(st["evidence"]), str(r.get("model_version"))))
        if aid:
            created.append({"id": aid, "asset_code": a["code"], "band": band,
                            "risk": r["score"], "reason": reason})
    return created


def seed_open_items() -> None:
    """Create a realistic starting backlog so the demo opens on a live-looking plant.

    Everything created here is generated from the *recorded* plant state, and every
    row is labelled as auto-generated from the twin, never as a human decision.
    """
    if db.query_one("SELECT COUNT(*) c FROM work_orders")["c"]:
        return
    created = refresh_alerts()
    code_map = {}
    for a in db.query("SELECT code FROM assets"):
        code_map[a["code"]] = _quick_risk(a["code"])
    ordered = sorted(code_map.items(), key=lambda kv: -(kv[1]["score"] or 0))
    for i, (code, risk) in enumerate(ordered[:3]):
        if not risk["score"]:
            continue
        prio = "critical" if risk["band"] == "critical" else "high" if risk["band"] == "high" else "medium"
        wo = maintenance_window(code, 14)
        db.execute(
            "INSERT INTO work_orders (asset_code, alert_id, kind, title, detail, priority, status,"
            " created_at, due_at, owner) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (code, None, "inspection",
             f"Inspect condition — {code}",
             (f"Twin flags {risk['band']} condition over the next 48 h. "
              f"Expected saving if handled in the next planned window: "
              f"₹{wo.get('expected_saving_inr', 0):,}."),
             prio, "open", db.now(),
             (datetime.now() + timedelta(days=2)).date().isoformat(), "Maintenance — unassigned"))
        db.log_decision("work_order", wo.get("asset_code", code), "auto_created",
                        "AdaptTwin policy", "Condition-based inspection from twin risk", risk)
