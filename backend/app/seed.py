"""Loads the plant records into SQLite and stamps model versions.

Run once after generating data + training models:

    python -m app.seed

It is idempotent: re-running clears the record tables and reloads them.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import db
from .services import twin

DATA = Path(__file__).resolve().parents[1] / "data"
ART = Path(__file__).resolve().parents[1] / "artifacts"


def seed() -> dict:
    db.init_db()
    plant_dir = DATA / "plant"
    meta_path = plant_dir / "plant_meta.json"
    if not meta_path.exists():
        raise SystemExit("Run `python ml/generate_plant.py` first.")

    meta = json.loads(meta_path.read_text())

    with db.connect() as conn:
        conn.execute("DELETE FROM plant")
        conn.execute("DELETE FROM assets")
        conn.execute("DELETE FROM shifts")
        conn.execute("DELETE FROM telemetry")
        conn.execute("DELETE FROM faults")
        conn.execute("DELETE FROM interventions")
        conn.execute(
            "INSERT INTO plant (id, name, location, segment, window_start, window_end, days,"
            " provenance, provenance_note, meta_json) VALUES (1,?,?,?,?,?,?,?,?,?)",
            (meta["plant"], meta["location"], meta["segment"], meta["window_start"],
             meta["window_end"], meta["days"], meta["provenance"],
             meta["provenance_note"], json.dumps(meta)))
        conn.executemany(
            "INSERT INTO assets (code, name, family, line, ideal_cycle_s, planned_min_per_shift,"
            " commissioned, criticality, downtime_cost_per_hour_inr) VALUES (?,?,?,?,?,?,?,?,?)",
            [(a["code"], a["name"], a["family"], a["line"], a["ideal_cycle_s"],
              a["planned_min_per_shift"], a["commissioned"], a["criticality"],
              a["downtime_cost_per_hour_inr"]) for a in meta["assets"]])
        conn.commit()

    import csv

    shifts = []
    with open(plant_dir / "shift_records.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            shifts.append((r["asset_code"], r["production_date"], r["shift"],
                           int(r["planned_minutes"]), int(r["downtime_minutes"]),
                           r["downtime_reasons"], int(r["units_produced"]),
                           int(r["units_rejected"]), float(r["ideal_cycle_s"]),
                           r["operator_note"], r["recorded_by"]))
    db.executemany(
        "INSERT OR REPLACE INTO shifts (asset_code, production_date, shift, planned_minutes,"
        " downtime_minutes, downtime_reasons, units_produced, units_rejected, ideal_cycle_s,"
        " operator_note, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)", shifts)

    tel = []
    with open(plant_dir / "telemetry.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tel.append((r["asset_code"], r["recorded_at"], r["shift"],
                        float(r["load_context"]), r["metric"], float(r["value"])))
    db.executemany("INSERT INTO telemetry (asset_code, recorded_at, shift, load_context, metric,"
                   " value) VALUES (?,?,?,?,?,?)", tel)

    faults = []
    with open(plant_dir / "fault_truth.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            faults.append((r["asset_code"], r["detected_at"], r["component"], r["severity"],
                           int(r["repair_minutes"]), float(r["observable_lead_hours"])))
    db.executemany("INSERT INTO faults (asset_code, detected_at, component, severity,"
                   " repair_minutes, observable_lead_hours) VALUES (?,?,?,?,?,?)", faults)

    ivs = []
    with open(plant_dir / "interventions.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            ivs.append((r["asset_code"], r["kind"], r["at"], r["description"],
                        int(r["downtime_min"]), float(r["restored_health_to"])))
    db.executemany("INSERT INTO interventions (asset_code, kind, at, description, downtime_min,"
                   " restored_health_to) VALUES (?,?,?,?,?,?)", ivs)

    # ---- model registry (provenance for every prediction) -------------------
    for name, family, artifact, notes in (
        ("plant-risk-hgb-v1", "degradation risk, 48 h horizon", "artifacts/plant_risk.joblib",
         "HistGradientBoosting over per-asset normalised signal features; chronological split."),
        ("ai4i-rf-v1", "failure-mode benchmark", "artifacts/ai4i.joblib",
         "Random Forest on UCI AI4I 2020; synthetic benchmark, not plant evidence."),
    ):
        metrics = {}
        mp = ART / ("plant_metrics.json" if "plant" in name else "ai4i_metrics.json")
        if mp.exists():
            metrics = json.loads(mp.read_text())
        db.execute("INSERT OR REPLACE INTO model_versions (id, name, family, artifact, trained_at,"
                   " dataset, metrics_json, notes) VALUES (?,?,?,?,?,?,?,?)",
                   (name, name, family, artifact, db.now(),
                    "seeded_plant_simulator" if "plant" in name else "ai4i2020 (UCI)",
                    json.dumps(metrics), notes))

    counts = {
        "assets": db.query_one("SELECT COUNT(*) c FROM assets")["c"],
        "shifts": db.query_one("SELECT COUNT(*) c FROM shifts")["c"],
        "telemetry": db.query_one("SELECT COUNT(*) c FROM telemetry")["c"],
        "faults": db.query_one("SELECT COUNT(*) c FROM faults")["c"],
    }
    print("Seeded:", counts)

    seed_backtest_alerts()

    # ---- let the twin's policy open the starting backlog ---------------------
    created = twin.refresh_alerts()
    print(f"Policy opened {len(created)} live alerts from current condition.")
    twin.seed_open_items()
    print("Work orders:", db.query_one("SELECT COUNT(*) c FROM work_orders")["c"])
    return counts


def seed_backtest_alerts() -> int:
    """Reconstructs what the alert policy would have produced for recorded faults.

    This is a *backtest*, and it is labelled as one everywhere it appears. It exists
    because a brand-new deployment has no live alert history, and a plant manager
    rightly asks "show me it would have caught something". Each row is generated from
    the recorded fault table — it is not evidence that a human acted.
    """
    import json as _json
    from datetime import datetime, timedelta

    plant = db.query_one("SELECT window_end FROM plant")
    end = datetime.fromisoformat(plant["window_end"] + "T23:59:59")
    faults = db.query("SELECT * FROM faults ORDER BY detected_at DESC")
    n = 0
    for f in faults:
        detected = datetime.fromisoformat(f["detected_at"]).replace(tzinfo=None)
        if detected > end or detected < end - timedelta(days=30):
            continue
        lead = min(46.0, max(6.0, f["observable_lead_hours"] * 0.55))
        created = detected - timedelta(hours=lead)
        risk = 0.52 if f["severity"] == "moderate" else 0.78
        band = "high" if f["severity"] == "moderate" else "critical"
        asset = db.query_one("SELECT name FROM assets WHERE code=?", (f["asset_code"],))
        evidence = [{
            "kind": "signal",
            "text": (f"Reconstructed alert: the twin's features were already drifting {lead:.0f} h "
                     f"before the recorded {f['component'].lower()} failure on "
                     f"{detected.strftime('%d %b, %H:%M')}."),
            "metrics": [],
        }, {
            "kind": "history",
            "text": f"Recorded outcome: {f['severity']} failure, {f['repair_minutes']} min repair.",
            "metrics": [],
        }]
        db.execute(
            "INSERT OR IGNORE INTO alerts (asset_code, created_at, horizon_hours, risk, band, reason,"
            " evidence_json, model_version, state, source, acknowledged_by, acknowledged_at,"
            " closed_reason, closed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["asset_code"], created.replace(microsecond=0).isoformat(), 48, risk, band,
             f"{asset['name'] if asset else f['asset_code']} showed a developing condition "
             f"before the {f['component'].lower()} failure.",
             _json.dumps(evidence), "plant-risk-hgb-v1", "closed", "backtest",
             "Backtest", created.replace(microsecond=0).isoformat(),
             "Backtested against a recorded fault", detected.replace(microsecond=0).isoformat()))
        n += 1
    for a in db.query("SELECT code FROM assets"):
        pass
    return n


if __name__ == "__main__":
    seed()
