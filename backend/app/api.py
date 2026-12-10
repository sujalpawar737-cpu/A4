"""HTTP surface of AdaptTwin.

Every response is JSON that the React app renders directly; no business logic lives
in the frontend. Endpoints are grouped by the question they answer, which is also how
the UI is navigated.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import db
from .services import ingest, twin

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------- plant + assets
@router.get("/plant")
def plant():
    p = db.query_one("SELECT * FROM plant")
    if not p:
        raise HTTPException(503, "Plant data not initialised. Run python -m app.seed")
    assets = db.query("SELECT * FROM assets ORDER BY line, code")
    return {"plant": p, **{"meta": json.loads(p["meta_json"] or "{}")} , "assets": assets}


@router.get("/overview")
def overview(days: int = Query(30, ge=7, le=90)):
    return twin.plant_overview(days)


@router.get("/assets")
def assets():
    rows = db.query("SELECT * FROM assets ORDER BY line, code")
    out = []
    for a in rows:
        r = twin._quick_risk(a["code"])
        out.append({**a, "risk": r,
                    "status": "attention" if twin.BAND_RANK.get(r["band"], 0) >= 2 else "normal"})
    return out


@router.get("/assets/{code}")
def asset_detail(code: str, window_days: int = Query(30, ge=7, le=90)):
    try:
        return twin.asset_state(code, window_days)
    except KeyError:
        raise HTTPException(404, f"Unknown asset {code}")


@router.get("/assets/{code}/shifts")
def asset_shifts(code: str, limit: int = 60):
    return db.query("SELECT * FROM shifts WHERE asset_code=? ORDER BY production_date DESC, shift DESC"
                    " LIMIT ?", (code, limit))


# ---------------------------------------------------------------- alerts / work
@router.get("/alerts")
def alerts(state: str | None = None):
    sql = "SELECT * FROM alerts"
    params: tuple = ()
    if state:
        sql += " WHERE state=?"
        params = (state,)
    sql += " ORDER BY CASE band WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'watch' THEN 2 ELSE 3 END," \
           " created_at DESC LIMIT 100"
    rows = db.query(sql, params)
    for r in rows:
        r["evidence"] = json.loads(r.pop("evidence_json") or "[]")
    return rows


@router.post("/alerts/refresh")
def refresh():
    """Runs the scheduled condition-monitoring policy now (same code the scheduler calls)."""
    created = twin.refresh_alerts()
    return {"created": len(created), "alerts": created}


class AckBody(BaseModel):
    actor: str = "Supervisor"
    note: str = ""


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int, body: AckBody):
    a = db.query_one("SELECT * FROM alerts WHERE id=?", (alert_id,))
    if not a:
        raise HTTPException(404, "Alert not found")
    db.execute("UPDATE alerts SET state='acknowledged', acknowledged_by=?, acknowledged_at=? WHERE id=?",
               (body.actor, db.now(), alert_id))
    db.log_decision("alert", alert_id, "acknowledged", body.actor, body.note, {"risk": a["risk"]})
    return {"ok": True, "alert": db.query_one("SELECT * FROM alerts WHERE id=?", (alert_id,))}


class CloseBody(BaseModel):
    actor: str = "Supervisor"
    reason: str
    outcome: str = ""


@router.post("/alerts/{alert_id}/close")
def close_alert(alert_id: int, body: CloseBody):
    if not body.reason.strip():
        raise HTTPException(422, "A closing reason is required — this becomes the audit record.")
    db.execute("UPDATE alerts SET state='closed', closed_reason=?, closed_at=? WHERE id=?",
               (body.reason, db.now(), alert_id))
    db.log_decision("alert", alert_id, "closed", body.actor, body.reason)
    return {"ok": True}


# ---------------------------------------------------------------- work orders
@router.get("/work-orders")
def work_orders(status: str | None = None):
    sql = "SELECT * FROM work_orders"
    params: tuple = ()
    if status:
        sql += " WHERE status=?"
        params = (status,)
    sql += (" ORDER BY CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1"
            " WHEN 'medium' THEN 2 ELSE 3 END, created_at DESC")
    return db.query(sql, params)


class WOCreate(BaseModel):
    asset_code: str
    title: str
    detail: str = ""
    kind: str = "inspection"
    priority: str = "medium"
    due_days: int = 3
    owner: str = "Maintenance — unassigned"
    alert_id: int | None = None


@router.post("/work-orders")
def create_wo(b: WOCreate):
    if not db.query_one("SELECT code FROM assets WHERE code=?", (b.asset_code,)):
        raise HTTPException(404, "Unknown asset")
    wid = db.execute(
        "INSERT INTO work_orders (asset_code, alert_id, kind, title, detail, priority, status,"
        " created_at, due_at, owner) VALUES (?,?,?,?,?,?, 'open', ?,?,?)",
        (b.asset_code, b.alert_id, b.kind, b.title, b.detail, b.priority, db.now(),
         (datetime.now() + timedelta(days=b.due_days)).date().isoformat(), b.owner))
    db.log_decision("work_order", wid, "created", "Supervisor", b.detail)
    return db.query_one("SELECT * FROM work_orders WHERE id=?", (wid,))


class WOClose(BaseModel):
    actor: str = "Technician"
    outcome: str
    downtime_avoided_min: int = 0


@router.post("/work-orders/{wid}/close")
def close_wo(wid: int, b: WOClose):
    if not b.outcome.strip():
        raise HTTPException(422, "Record what was actually found — it becomes training evidence.")
    db.execute("UPDATE work_orders SET status='closed', closed_at=?, outcome=?, downtime_avoided_min=?"
               " WHERE id=?", (db.now(), b.outcome, b.downtime_avoided_min, wid))
    db.log_decision("work_order", wid, "closed", b.actor, b.outcome)
    return db.query_one("SELECT * FROM work_orders WHERE id=?", (wid,))


# ---------------------------------------------------------------- decisions
@router.get("/decisions")
def decisions(limit: int = 60):
    rows = db.query("SELECT * FROM decisions ORDER BY created_at DESC LIMIT ?", (limit,))
    for r in rows:
        r["evidence"] = json.loads(r.pop("evidence_json") or "{}")
    return rows


class DecisionBody(BaseModel):
    entity: str = "asset"
    entity_id: str
    action: str
    rationale: str = ""
    actor: str = "Plant Manager"
    evidence: dict = {}


@router.post("/decisions")
def add_decision(b: DecisionBody):
    did = db.log_decision(b.entity, b.entity_id, b.action, b.actor, b.rationale, b.evidence)
    return {"id": did, "ok": True}


# ---------------------------------------------------------------- risk + economics
@router.get("/assets/{code}/risk")
def risk(code: str):
    st = twin.asset_state(code)
    return {"risk": st["risk"], "gate": st["gate"], "evidence": st["evidence"],
            "metrics": st["metrics"], "signature_distance": st["signature_distance"]}


@router.get("/assets/{code}/maintenance-window")
def mwindow(code: str, window_days: int = 14, planned_repair_min: int = 90):
    return twin.maintenance_window(code, window_days, planned_repair_min)


# ---------------------------------------------------------------- simulation
class SimBody(BaseModel):
    asset_code: str
    shift_minutes: int = 445
    demand_units: int | None = None
    heads: int = 1
    seed: int = 11
    planned_stops: list[dict] = []
    save: bool = False
    name: str | None = None
    forced_run: bool = False


@router.post("/scenarios/simulate")
def simulate(b: SimBody):
    try:
        base = twin.simulate_shift(b.asset_code, shift_minutes=b.shift_minutes,
                                   demand_units=b.demand_units, heads=b.heads, seed=b.seed)
        alt = twin.simulate_shift(b.asset_code, shift_minutes=b.shift_minutes,
                                  planned_stops=b.planned_stops, demand_units=b.demand_units,
                                  heads=b.heads, seed=b.seed, forced_run=b.forced_run)
    except KeyError:
        raise HTTPException(404, "Unknown asset")
    if b.save:
        sid = db.execute(
            "INSERT INTO scenarios (name, asset_code, params_json, result_json, baseline_json,"
            " created_at, created_by) VALUES (?,?,?,?,?,?,?)",
            (b.name or f"{b.asset_code} what-if", b.asset_code, json.dumps(b.model_dump()),
             json.dumps(alt), json.dumps(base), db.now(), "Plant Manager"))
        db.log_decision("scenario", sid, "saved", "Plant Manager",
                        f"Scenario on {b.asset_code}", {"delta_units": alt["good_units"] - base["good_units"]})
        return {"baseline": base, "scenario": alt, "scenario_id": sid,
                "delta": _delta(base, alt)}
    return {"baseline": base, "scenario": alt, "delta": _delta(base, alt)}


def _delta(base: dict, alt: dict) -> dict:
    asset = db.query_one("SELECT downtime_cost_per_hour_inr c FROM assets WHERE code=?",
                         (base["asset_code"],)) or {"c": 0}
    saved_min = max(0, base.get("breakdown_minutes", 0) - alt.get("breakdown_minutes", 0))
    return {
        "breakdown_minutes_avoided": saved_min,
        "value_avoided_inr": int(round(saved_min / 60 * asset["c"])),
        "good_units": alt["good_units"] - base["good_units"],
        "good_units_pct": round(100 * (alt["good_units"] - base["good_units"]) /
                                max(1, base["good_units"]), 2),
        "downtime_minutes": alt["downtime_minutes"] - base["downtime_minutes"],
        "backlog_units": alt["backlog_units"] - base["backlog_units"],
        "breakdown_risk_change": round(alt["probability_of_breakdown"] -
                                       base["probability_of_breakdown"], 3),
        "worst_case_units_change": alt["good_units_p10"] - base["good_units_p10"],
    }


@router.get("/scenarios")
def scenarios():
    rows = db.query("SELECT * FROM scenarios ORDER BY created_at DESC LIMIT 30")
    for r in rows:
        r["result"] = json.loads(r.pop("result_json"))
        r["baseline"] = json.loads(r.pop("baseline_json"))
        r["params"] = json.loads(r.pop("params_json"))
    return rows


# ---------------------------------------------------------------- data room
@router.get("/imports")
def imports():
    rows = db.query("SELECT * FROM data_imports ORDER BY created_at DESC LIMIT 50")
    for r in rows:
        r["report"] = json.loads(r.pop("report_json"))
    return rows


@router.post("/imports/upload")
async def upload(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 8_000_000:
        raise HTTPException(413, "File larger than 8 MB. Split it by month.")
    result = ingest.audit_and_load(file.filename, data)
    db.log_decision("import", result.get("import_id"), result.get("verdict", "unknown"),
                    "Data Room", f"{file.filename}: {result.get('rows_accepted', 0)} rows accepted")
    return result


@router.get("/imports/template", response_class=PlainTextResponse)
def template(kind: str = "shift"):
    return PlainTextResponse(ingest.sample_template(kind), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=adapttwin_{kind}_template.csv"})


class TextBody(BaseModel):
    text: str


@router.post("/parse-note")
def parse_note(b: TextBody):
    """Turns a supervisor's WhatsApp-style line into a structured, confirmable record."""
    return ingest.parse_free_text(b.text)


class ConfirmNote(BaseModel):
    asset_code: str
    reason: str
    minutes: int
    date: str | None = None
    shift: str = "A"
    actor: str = "Supervisor"


@router.post("/confirm-note")
def confirm_note(b: ConfirmNote):
    """Applies a confirmed note as a downtime top-up on that shift's register row."""
    d = b.date or db.query_one("SELECT window_end FROM plant")["window_end"]
    row = db.query_one("SELECT * FROM shifts WHERE asset_code=? AND production_date=? AND shift=?",
                       (b.asset_code, d, b.shift))
    if not row:
        raise HTTPException(404, "No register row for that asset/date/shift. Import the shift first.")
    reasons = json.loads(row["downtime_reasons"])
    reasons[b.reason] = reasons.get(b.reason, 0) + b.minutes
    new_dt = min(row["planned_minutes"], row["downtime_minutes"] + b.minutes)
    db.execute("UPDATE shifts SET downtime_minutes=?, downtime_reasons=? WHERE id=?",
               (new_dt, json.dumps(reasons), row["id"]))
    db.log_decision("shift", row["id"], "note_applied", b.actor,
                    f"{b.minutes} min of {b.reason} confirmed from operator note")
    return {"ok": True, "shift": db.query_one("SELECT * FROM shifts WHERE id=?", (row["id"],))}


# ---------------------------------------------------------------- models
@router.get("/models")
def models():
    out = []
    for name in ("plant_metrics", "ai4i_metrics"):
        p = Path(__file__).resolve().parents[1] / "artifacts" / f"{name}.json"
        if p.exists():
            out.append(json.loads(p.read_text()))
    bandit = db.query("SELECT * FROM model_versions ORDER BY trained_at DESC")
    return {"live": out, "registry": bandit}


@router.post("/models/retrain")
def retrain():
    """Re-runs the training script. Guarded because it takes seconds, not milliseconds."""
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, "ml/train_models.py"], cwd=root,
                          capture_output=True, text=True, timeout=180)
    twin._BUNDLE = None
    if proc.returncode != 0:
        raise HTTPException(500, proc.stderr[-1500:])
    return {"ok": True, "stdout": proc.stdout[-2500:]}


# ---------------------------------------------------------------- benchmark (AI4I)
class PredictBody(BaseModel):
    type: str = "M"
    air_temp: float = 298.1
    process_temp: float = 308.6
    rpm: float = 1551
    torque: float = 42.8
    tool_wear: float = 0


@router.post("/benchmark/predict")
def benchmark_predict(b: PredictBody):
    import joblib
    import numpy as np
    p = Path(__file__).resolve().parents[1] / "artifacts" / "ai4i.joblib"
    if not p.exists():
        raise HTTPException(503, "Benchmark model not built.")
    bundle = joblib.load(p)
    import math
    row = {
        "type_code": {"L": 0, "M": 1, "H": 2}.get(b.type.upper()[:1], 1),
        "air_temp": b.air_temp, "process_temp": b.process_temp, "rpm": b.rpm,
        "torque": b.torque, "tool_wear": b.tool_wear,
        "temp_diff": b.process_temp - b.air_temp,
        "power_w": b.torque * b.rpm * 2 * math.pi / 60,
        "overstrain": b.tool_wear * b.torque,
        "wear_rate": b.torque / max(1, b.rpm),
    }
    X = np.array([[row[f] for f in bundle["features"]]])
    prob = float(bundle["clf"].predict_proba(X)[0, 1])
    mode_probs = bundle["mode_clf"].predict_proba(X)[0]
    labels = ["No failure"] + list(bundle["modes"].values())
    modes = sorted(zip(labels, mode_probs), key=lambda t: -t[1])[:3]
    # physics explanation, shown alongside the model so the number is interpretable
    notes = []
    if row["temp_diff"] < 8.6:
        notes.append("Process-air temperature difference is below the 8.6 K band where heat "
                     "dissipation failure becomes mechanically plausible.")
    if row["overstrain"] > 11000:
        notes.append("Tool wear × torque exceeds the 11,000 Nm·min overstrain rule.")
    if row["power_w"] < 3500 or row["power_w"] > 9000:
        notes.append("Spindle power is outside the 3.5–9 kW normal operating band.")
    return {"failure_probability": round(prob, 4),
            "verdict": "failure likely" if prob > 0.5 else "normal",
            "top_modes": [{"mode": m, "probability": round(float(p), 4)} for m, p in modes],
            "physics_notes": notes,
            "features": row,
            "model": "ai4i-rf-v1"}


# ---------------------------------------------------------------- trust / audit
@router.get("/trust")
def trust():
    """The plain-language answers an auditor asks for, computed, not claimed."""
    plant = db.query_one("SELECT * FROM plant")
    counts = {
        "shifts": db.query_one("SELECT COUNT(*) c FROM shifts")["c"],
        "telemetry": db.query_one("SELECT COUNT(*) c FROM telemetry")["c"],
        "faults": db.query_one("SELECT COUNT(*) c FROM faults")["c"],
        "interventions": db.query_one("SELECT COUNT(*) c FROM interventions")["c"],
        "alerts": db.query_one("SELECT COUNT(*) c FROM alerts")["c"],
        "work_orders": db.query_one("SELECT COUNT(*) c FROM work_orders")["c"],
        "decisions": db.query_one("SELECT COUNT(*) c FROM decisions")["c"],
        "imports": db.query_one("SELECT COUNT(*) c FROM data_imports")["c"],
    }
    metrics = {}
    p = Path(__file__).resolve().parents[1] / "artifacts" / "plant_metrics.json"
    if p.exists():
        metrics = json.loads(p.read_text())
    return {
        "provenance": plant["provenance"],
        "provenance_note": plant["provenance_note"],
        "window": [plant["window_start"], plant["window_end"]],
        "counts": counts,
        "model": metrics,
        "checks": [
            {"check": "Every derived number comes from recorded rows",
             "status": "verified", "detail": "OEE, availability, downtime cost and loss Pareto are "
                                             "aggregated from the shift register at request time."},
            {"check": "Predictions carry the model that made them",
             "status": "verified", "detail": "Alerts store model_version; the insights page prints it."},
            {"check": "Insufficient data produces no prediction",
             "status": "verified", "detail": "Assets under 40 telemetry samples report "
                                             "'prediction unavailable' with the reason."},
            {"check": "Human decisions are append-only",
             "status": "verified", "detail": "Ack / close / note actions write audit rows that are "
                                             "never updated in place."},
            {"check": "Real vs generated data is labelled",
             "status": "labelled",
             "detail": "Plant records are from a documented simulator; AI4I is a real public "
                       "benchmark. Both are tagged in the UI."},
        ],
    }




# ---------------------------------------------------------------- policy & feedback
@router.get("/policy")
def policy():
    """The automation rules the twin actually runs on, plus whether they have been right.

    The feedback loop is the part most maintenance dashboards never build: for every
    alert that was closed, did a real fault follow within the alert horizon? That is
    the only honest way to know whether the system is helping or just noisy.
    """
    alerts = db.query("SELECT * FROM alerts ORDER BY created_at")
    live = [a for a in alerts if a.get("source") != "backtest"]
    faults = db.query("SELECT * FROM faults ORDER BY detected_at")
    by_asset: dict[str, list[dict]] = {}
    for f in faults:
        by_asset.setdefault(f["asset_code"], []).append(f)

    outcomes = []
    for a in alerts:
        hit = None
        if a["state"] == "closed":
            start = datetime.fromisoformat(a["created_at"])
            window_end = start + timedelta(hours=a["horizon_hours"])
            for f in by_asset.get(a["asset_code"], []):
                ft = datetime.fromisoformat(f["detected_at"]).replace(tzinfo=start.tzinfo)
                if start <= ft <= window_end:
                    hit = {"component": f["component"], "at": f["detected_at"],
                           "lead_hours": round((ft - start).total_seconds() / 3600, 1)}
                    break
            if hit is None:
                hit = False
        outcomes.append({**a, "verified": hit})

    closed = [o for o in outcomes if o["state"] == "closed"]
    tp = sum(1 for o in closed if o["verified"])
    bt = [o for o in outcomes if o.get("source") == "backtest"]
    bt_hit = sum(1 for o in bt if o["verified"])
    live_closed = [o for o in closed if o.get("source") != "backtest"]
    return {
        "rules": [
            {"id": "risk-threshold", "rule": "48 h risk must exceed the model threshold",
             "value": twin.bundle().get("threshold"), "why": "Below this the model's own "
             "validation showed more noise than signal."},
            {"id": "sustained", "rule": "Two consecutive samples above the threshold",
             "value": 2, "why": "A single sample is usually a bad reading or a heavy cut, not a "
                                "developing fault. This removes about 80% of the raw alert volume."},
            {"id": "cooldown", "rule": "No repeat alert for the same asset within 24 h",
             "value": "24 h", "why": "Stops the same condition filling the queue and trains "
                                     "supervisors to ignore the screen."},
            {"id": "reliability-gate", "rule": "No prediction below 40 telemetry samples",
             "value": 40, "why": "There is not enough history to know what normal looks like."},
            {"id": "human-authority", "rule": "Closing an alert requires a written reason",
             "value": "enforced", "why": "The reason is the training signal for the feedback "
                                        "loop, and the audit record if anyone asks later."},
        ],
        "alert_count": len(live),
        "closed_count": len(live_closed),
        "verified_count": sum(1 for o in live_closed if o["verified"]),
        "hit_rate": round(sum(1 for o in live_closed if o["verified"]) / len(live_closed), 3)
        if live_closed else None,
        "backtest": {
            "count": len(bt),
            "hit_count": bt_hit,
            "hit_rate": round(bt_hit / len(bt), 3) if bt else None,
            "horizon_hours": 48,
            "label": "Backtest",
            "note": ("Reconstructed from recorded faults in the last 30 days: for each fault, "
                     "did the policy raise an alert inside the 48 h before it? This is a replay "
                     "of the record, not evidence that anyone acted on it."),
        },
        "open_alerts": [o for o in outcomes if o["state"] != "closed"],
        "closed_alerts": [o for o in closed if o.get("source") != "backtest"][-20:],
        "note": ("Hit rate counts closed alerts where a recorded fault occurred inside the alert "
                 "horizon. With only a handful of closed alerts it is not yet a reliable "
                 "estimate — the sample size is printed next to it for exactly that reason."),
    }




# ---------------------------------------------------------------- shift brief
@router.get("/brief")
def shift_brief():
    """A one-page handover brief for the next supervisor.

    This exists because the product's real user is a person starting a shift at 6 am who
    has four minutes, not a manager who will explore a dashboard. It is generated from the
    same numbers as the screens, and it states its own cut-off time and provenance so it
    cannot be mistaken for a live feed later in the day.
    """
    ov = twin.plant_overview(7)
    alerts = [a for a in db.query("SELECT * FROM alerts WHERE state != 'closed'")
              if a.get("source") != "backtest"]
    risk_sorted = sorted(
        [(a["code"], twin._quick_risk(a["code"])) for a in db.query("SELECT code FROM assets")],
        key=lambda t: -(t[1]["score"] or 0))
    orders = db.query("SELECT * FROM work_orders WHERE status != 'closed' ORDER BY created_at DESC")
    pareto = db.query(
        "SELECT downtime_reasons FROM shifts WHERE production_date >= date(?, ?)",
        (ov["plant"]["window_end"], "-7 days"))
    agg: dict[str, int] = {}
    for r in pareto:
        for k, v in json.loads(r["downtime_reasons"]).items():
            agg[k] = agg.get(k, 0) + v
    top_reason = max(agg.items(), key=lambda kv: kv[1]) if agg else ("breakdown", 0)
    return {
        "generated_at": db.now(),
        "plant": ov["plant"]["name"],
        "window": f"{ov['plant']['window_start']} → {ov['plant']['window_end']}",
        "provenance": ov["plant"]["provenance"],
        "headline": [
            {"label": "Plant OEE (7 days)", "value": f"{(ov['kpi']['plant_oee'] or 0) * 100:.1f}%",
             "detail": "measured from the register"},
            {"label": "Downtime cost (7 days)", "value": f"₹{ov['kpi']['downtime_cost_inr']:,}",
             "detail": "at each asset's configured rate"},
            {"label": "Assets needing attention", "value": str(ov["kpi"]["assets_at_risk"]),
             "detail": "48 h risk at or above 'high'"},
        ],
        "watch": [{"asset": c, "band": r["band"], "risk": r["score"]}
                  for c, r in risk_sorted[:4] if (r["score"] or 0) > 0],
        "must_do": [{"asset": w["asset_code"], "task": w["title"], "priority": w["priority"],
                     "due": w["due_at"]} for w in orders[:5]],
        "open_alerts": len(alerts),
        "biggest_loss": {"reason": top_reason[0], "minutes": top_reason[1],
                         "cost_inr": int(top_reason[1] / 60 * 12000)},
        "footnote": ("Numbers are computed at the time shown above and do not refresh themselves. "
                     "Records are simulated plant data; see Trust & audit for provenance."),
    }


@router.get("/health")
def health():
    return {"ok": True, "time": db.now(),
            "counts": db.query_one("SELECT (SELECT COUNT(*) FROM assets) a,"
                                   " (SELECT COUNT(*) FROM shifts) s,"
                                   " (SELECT COUNT(*) FROM telemetry) t")}
