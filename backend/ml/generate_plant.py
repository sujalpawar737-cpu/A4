"""
AdaptTwin — Seeded Plant Record Generator
=========================================
Generates the *demonstration plant* operating records used by the twin.

WHY THIS FILE EXISTS AND WHY IT IS HONEST
-----------------------------------------
An Indian MSME will not hand over 90 days of production registers to a student
project before a pilot agreement exists. So the demo plant records are produced by
this documented, seeded generator instead of being presented as real observations.

The generator is *not* a random number script. It models a plant as a causal
process:

    latent machine health h(t)  ->  telemetry (vibration, temp, load...)
                                ->  breakdown probability  -> downtime minutes
                                ->  cycle-time stretch & reject rate
                                ->  OEE = Availability x Performance x Quality

Because the generator keeps the ground truth (when a machine truly failed), the
twin can be validated on things a real factory usually cannot measure:
  * detection lead time  (how many hours of warning preceded the true event)
  * false-alert burden   (how many alerts per machine-week were noise)
  * RUL error            (predicted hours-to-window vs. truth)

Every row produced here is labelled `source = 'seeded_plant_simulator'` in the
database. The UI shows that label everywhere. When a real pilot starts, this file
is replaced by the CSV/Excel importer and nothing downstream changes.

Reproducibility: fixed seed, fixed window. Re-running gives byte-identical CSVs.
"""

from __future__ import annotations

import csv
import json
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SEED = 20261210
END_DATE = date(2026, 12, 9)          # last completed production day
DAYS = 90
START_DATE = END_DATE - timedelta(days=DAYS - 1)

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "plant"

SHIFTS = [("A", 6, 14), ("B", 14, 22), ("C", 22, 6)]


# ---------------------------------------------------------------------------
# Asset definitions
# ---------------------------------------------------------------------------
@dataclass
class Asset:
    code: str
    name: str
    family: str            # cnc_turning | cnc_milling | grinding | compressor | chiller | cmm
    line: str
    ideal_cycle_s: float   # seconds per piece at nameplate speed
    planned_min_per_shift: int
    stress: float          # how fast health decays per run-hour
    base_reject_pct: float
    sensor_profile: str
    commissioned: str
    criticality: str        # A/B/C — drives cost of downtime per hour
    # runtime state
    health: float = 1.0
    since_pm_hours: float = 0.0
    wear_index: float = 0.0
    incubating: bool = False          # a defect is developing right now
    fault_age_h: float = 0.0          # run-hours since the defect started
    fault_component: str = ""


ASSETS: list[Asset] = [
    Asset("CNC-01", "CNC Turning Centre 01", "cnc_turning", "Line A", 96, 445, 0.00210,
          1.4, "spindle", "2019-04-12", "A", health=0.90),
    Asset("CNC-02", "CNC Turning Centre 02", "cnc_turning", "Line A", 104, 445, 0.00225,
          1.8, "spindle", "2019-04-12", "A", health=0.86),
    Asset("CNC-03", "CNC Turning Centre 03", "cnc_turning", "Line A", 88, 445, 0.00410,
          2.6, "spindle", "2017-09-02", "A", health=0.66),   # ageing; known problem asset
    Asset("VMC-01", "Vertical Machining Centre 01", "cnc_milling", "Line B", 132, 440, 0.00135,
          1.0, "spindle", "2021-02-18", "A", health=0.95),
    Asset("VMC-02", "Vertical Machining Centre 02", "cnc_milling", "Line B", 148, 440, 0.00180,
          1.3, "spindle", "2021-02-18", "B", health=0.88),
    Asset("GRD-01", "Cylindrical Grinder 01", "grinding", "Line C", 118, 430, 0.00290,
          3.0, "grinding", "2018-06-25", "B", health=0.80),
    Asset("GRD-02", "Cylindrical Grinder 02", "grinding", "Line C", 126, 430, 0.00170,
          2.0, "grinding", "2020-11-07", "B", health=0.89),
    Asset("CMP-01", "Screw Air Compressor 01", "compressor", "Utility", 0, 480, 0.00320,
          0.0, "compressor", "2016-03-15", "A", health=0.74),  # developing fault, mid-window
    Asset("CMP-02", "Screw Air Compressor 02", "compressor", "Utility", 0, 480, 0.00120,
          0.0, "compressor", "2022-08-30", "B", health=0.94),
    Asset("CHL-01", "Coolant Chiller Unit", "chiller", "Utility", 0, 480, 0.00250,
          0.0, "chiller", "2019-12-04", "B", health=0.84),
    Asset("CMM-01", "CMM Inspection Station", "cmm", "Inspection", 0, 420, 0.00100,
          0.0, "cmm", "2023-01-20", "C", health=0.96),
    Asset("PKS-01", "Packaging & Labelling Station", "packaging", "Dispatch", 0, 420, 0.00270,
          0.6, "packaging", "2020-05-11", "C", health=0.86),
]

# Hourly downtime cost (INR) by criticality — used by the decision engine
DOWNTIME_COST_PER_H = {"A": 18500, "B": 11200, "C": 5400}

DT_REASONS = {
    "breakdown": (0.22, "Unplanned failure"),
    "tool_change": (0.20, "Tool change"),
    "setup": (0.16, "Setup / changeover"),
    "no_operator": (0.11, "Operator unavailable"),
    "material_wait": (0.12, "Awaiting raw material"),
    "quality_hold": (0.07, "Quality hold / rework"),
    "planned_pm": (0.06, "Planned preventive maintenance"),
    "power": (0.06, "Power interruption"),
}


@dataclass
class FaultEpisode:
    asset_code: str
    detected_at: datetime      # ground truth moment of failure
    component: str
    severity: str
    repair_minutes: int
    lead_hours: float          # how long the degradation was observable beforehand


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _sensor_row(asset: Asset, ts: datetime, load: float, rng: random.Random) -> dict:
    """Telemetry is a function of latent health, current load and sensor noise.

    This is the causal link that makes prognostics possible: as health falls, the
    measurable symptoms move (vibration up, pressure/temperature drift, load spread up).
    """
    h = asset.health
    deg = 1.0 - h                       # 0 healthy .. 1 failed
    wear = asset.wear_index
    if asset.sensor_profile == "spindle":
        vib = 0.62 + 2.9 * deg ** 1.6 + 0.35 * wear + 0.11 * load + rng.gauss(0, 0.10)
        temp = 38.0 + 13.5 * deg ** 1.3 + 2.1 * load + rng.gauss(0, 0.9)
        load_pct = _clamp(58 + 16 * load + 11 * deg + rng.gauss(0, 2.6), 12, 108)
        aux = 4.6 + 1.9 * deg + rng.gauss(0, 0.12)      # hydraulic pressure bar
        coolant = 21.8 + 3.4 * deg + 1.2 * load + rng.gauss(0, 0.5)
        return {"vibration_mm_s": vib, "bearing_temp_c": temp, "spindle_load_pct": load_pct,
                "hydraulic_pressure_bar": aux, "coolant_temp_c": coolant}
    if asset.sensor_profile == "grinding":
        vib = 0.81 + 2.2 * deg ** 1.5 + 0.22 * wear + rng.gauss(0, 0.12)
        temp = 34.2 + 10.4 * deg + 1.6 * load + rng.gauss(0, 0.8)
        load_pct = _clamp(61 + 12 * load + 9 * deg + rng.gauss(0, 2.2), 15, 105)
        dress = 0.42 + 1.7 * wear + rng.gauss(0, 0.05)    # wheel dress index
        coolant = 19.6 + 2.8 * deg + rng.gauss(0, 0.6)
        return {"vibration_mm_s": vib, "bearing_temp_c": temp, "spindle_load_pct": load_pct,
                "wheel_dress_index": dress, "coolant_temp_c": coolant}
    if asset.sensor_profile == "compressor":
        press = 7.08 - 1.05 * deg + 0.13 * load + rng.gauss(0, 0.055)
        oil = 71.0 + 21.0 * deg + 3.2 * load + rng.gauss(0, 1.1)
        current = 27.5 + 7.4 * deg + 3.1 * load + rng.gauss(0, 0.7)
        dew = 3.1 + 4.8 * deg + rng.gauss(0, 0.4)
        vib = 1.35 + 2.35 * deg ** 1.4 + rng.gauss(0, 0.14)
        return {"discharge_pressure_bar": press, "oil_temp_c": oil, "motor_current_a": current,
                "dew_point_c": dew, "vibration_mm_s": vib}
    if asset.sensor_profile == "chiller":
        flow = 41.5 - 9.2 * deg + rng.gauss(0, 1.0)
        supply = 12.4 + 4.1 * deg + rng.gauss(0, 0.35)
        current = 14.2 + 5.3 * deg + rng.gauss(0, 0.5)
        press = 4.35 + 1.15 * deg + rng.gauss(0, 0.09)
        return {"chilled_flow_lpm": flow, "supply_temp_c": supply, "motor_current_a": current,
                "refrigerant_pressure_bar": press, "vibration_mm_s": 0.55 + 1.4 * deg + rng.gauss(0, .06)}
    if asset.sensor_profile == "cmm":
        acc = 0.94 + 0.05 * deg + rng.gauss(0, 0.004)
        temp = 20.1 + 0.7 * deg + rng.gauss(0, 0.08)
        load_pct = _clamp(44 + 10 * load + rng.gauss(0, 1.8), 8, 96)
        return {"positional_accuracy_mm": acc, "ambient_temp_c": temp, "probe_load_pct": load_pct,
                "vibration_mm_s": 0.18 + 0.5 * deg + rng.gauss(0, .03)}
    # packaging
    speed = 68 - 21 * deg + rng.gauss(0, 1.3)
    torque = 1.15 + 0.62 * deg + rng.gauss(0, 0.05)
    return {"line_speed_pcs_min": speed, "seal_torque_nm": torque,
            "motor_current_a": 5.4 + 2.1 * deg + rng.gauss(0, 0.22),
            "vibration_mm_s": 0.44 + 1.55 * deg + rng.gauss(0, .07)}


COMPONENTS = {
    "spindle": ["Spindle bearing set", "Drive belt & pulley", "Tool turret index sensor", "Spindle encoder coupling"],
    "grinding": ["Wheel head bearings", "Wheel spindle motor", "Dressing unit", "Coolant nozzle block"],
    "compressor": ["Discharge valve", "Oil separator element", "Drive coupling", "Cooling fan assembly"],
    "chiller": ["Condenser coil", "Refrigerant pump seal", "Flow sensor", "Compressor relay"],
    "cmm": ["Probe head", "Air bearing rail", "Temperature compensation sensor"],
    "packaging": ["Seal jaw heater", "Conveyor drive motor", "Label web sensor"],
}


def generate():
    rng = random.Random(SEED)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    telemetry_rows: list[dict] = []
    shift_rows: list[dict] = []
    events: list[FaultEpisode] = []
    interventions: list[dict] = []      # PM / repair actions

    for asset in ASSETS:
        asset.wear_index = {"CNC-03": 0.62, "CMP-01": 0.48, "GRD-01": 0.55}.get(asset.code, rng.uniform(0.05, 0.3))

        for d in range(DAYS):
            day = START_DATE + timedelta(days=d)
            for sname, sh, eh in SHIFTS:
                shift_start = datetime.combine(day, datetime.min.time()).replace(hour=sh % 24)
                run_hours = (eh - sh) % 24 or 8
                # planned PM window on a subset of Tuesdays, shift A
                pm_planned = (day.weekday() == 1 and sname == "A" and asset.criticality != "A"
                              and rng.random() < 0.55)
                planned_min = asset.planned_min_per_shift
                if pm_planned:
                    planned_min -= rng.choice([45, 60, 60, 90])

                load = _clamp(0.72 + 0.22 * math.sin(d / 9.5) + rng.gauss(0, 0.09), 0.30, 1.15)
                if asset.planned_min_per_shift == 0:
                    load = _clamp(rng.gauss(0.55, 0.12), 0.25, 0.95)

                # ---- health decay through the shift -------------------------------
                # Two mechanisms, both physical:
                #   (1) slow wear  -> gradual OEE erosion
                #   (2) fault incubation -> a developing defect (bearing spall, valve leak)
                #       that makes health fall faster and faster until it fails.
                effective_run_min = planned_min * (0.90 - 0.30 * (1 - asset.health))
                run_hours = effective_run_min / 60.0
                decay = asset.stress * run_hours * (0.65 + 0.55 * load)
                if asset.incubating:
                    decay *= 2.4
                    asset.fault_age_h += run_hours
                asset.health = _clamp(asset.health - decay, 0.03, 1.0)
                asset.since_pm_hours += run_hours

                # Start incubating a new defect if the machine is healthy enough
                if (not asset.incubating) and asset.health > 0.82 and rng.random() < 0.008:
                    asset.incubating = True
                    asset.fault_age_h = 0.0
                    asset.fault_component = rng.choice(COMPONENTS[asset.sensor_profile])
                if asset.sensor_profile in ("grinding", "spindle"):
                    asset.wear_index = _clamp(asset.wear_index + rng.uniform(0.004, 0.013), 0, 1)

                # ---- telemetry: 2 samples per shift --------------------------------
                for k in range(2):
                    ts = shift_start + timedelta(hours=1.5 + k * 3.5)
                    vals = _sensor_row(asset, ts, load, rng)
                    drop = rng.choice(list(vals.keys())) if rng.random() < 0.018 else None
                    for metric, value in vals.items():
                        if metric == drop:
                            continue      # missing channel -> row simply absent
                        telemetry_rows.append({
                            "asset_code": asset.code,
                            "recorded_at": ts.replace(tzinfo=timezone.utc).isoformat(),
                            "shift": sname,
                            "load_context": round(load, 3),
                            "metric": metric,
                            "value": round(value, 4),
                        })

                # ---- the run-to-failure choice -------------------------------------
                # A real MSME keeps running a degrading machine because the shift target
                # is today. So a machine in bad condition only sometimes gets stopped for a
                # mechanical reason. That trade-off drops repair frequency but makes the
                # stops that do happen longer and more damaging — which is exactly the
                # behaviour the twin has to be able to see.
                if asset.health < 0.28 and rng.random() < 0.075:
                    comp = asset.fault_component or rng.choice(COMPONENTS[asset.sensor_profile])
                    sev = "major"
                    repair = int(_clamp(rng.gauss(195, 40), 90, 340))
                    events.append(FaultEpisode(asset.code, shift_start + timedelta(hours=rng.uniform(1, 5)),
                                               comp, sev, repair, round(_clamp((1 - asset.health) * 240, 5, 210), 1)))
                    interventions.append({
                        "asset_code": asset.code, "kind": "repair", "at": day.isoformat(),
                        "description": f"Deferred repair — {comp} (ran to failure)",
                        "downtime_min": repair,
                        "restored_health_to": round(_clamp(asset.health + rng.uniform(0.6, 0.78), 0, 1), 3),
                    })
                    dt_break = repair
                    asset.health = _clamp(asset.health + rng.uniform(0.6, 0.78), 0.35, 1.0)
                    asset.incubating = False
                    asset.fault_age_h = 0.0
                    asset.fault_component = ""
                    asset.wear_index = max(0.02, asset.wear_index * 0.3)
                    asset.since_pm_hours = 0.0
                else:
                    dt_break = 0

                # ---- breakdown decision --------------------------------------------
                fail_prob = 0.0
                if asset.health < 0.55:
                    fail_prob = ((0.55 - asset.health) / 0.55) ** 1.8 * 0.30
                if asset.incubating:
                    fail_prob += 0.0022 * (1 + asset.fault_age_h / 55.0)
                if dt_break == 0 and rng.random() < fail_prob:
                    comp = asset.fault_component or rng.choice(COMPONENTS[asset.sensor_profile])
                    sev = "major" if asset.health < 0.20 else "moderate"
                    repair = int(rng.gauss(150 if sev == "major" else 85, 28))
                    repair = _clamp(repair, 35, 330)
                    dt_break = repair
                    lead = (1.0 - asset.health) * 210 + rng.gauss(0, 6)
                    events.append(FaultEpisode(asset.code, shift_start + timedelta(hours=rng.uniform(0.8, 5.6)),
                                               comp, sev, repair, round(_clamp(lead, 5, 180), 1)))
                    interventions.append({
                        "asset_code": asset.code, "kind": "repair", "at": (shift_start + timedelta(hours=2)).date().isoformat(),
                        "description": f"Breakdown repair — {comp}", "downtime_min": repair,
                        "restored_health_to": round(_clamp(asset.health + rng.uniform(0.52, 0.68), 0, 1), 3),
                    })
                    asset.health = _clamp(asset.health + rng.uniform(0.52, 0.68), 0.30, 1.0)
                    asset.wear_index = max(0.02, asset.wear_index * rng.uniform(0.25, 0.5))
                    asset.since_pm_hours = 0.0
                    asset.incubating = False
                    asset.fault_age_h = 0.0
                    asset.fault_component = ""

                if pm_planned and dt_break == 0:
                    pm_min = 60
                    interventions.append({
                        "asset_code": asset.code, "kind": "preventive", "at": day.isoformat(),
                        "description": "Scheduled preventive maintenance", "downtime_min": pm_min,
                        "restored_health_to": round(_clamp(asset.health + 0.14, 0, 1), 3),
                    })
                    asset.health = _clamp(asset.health + 0.14, 0, 1)
                    asset.wear_index = max(0.03, asset.wear_index * 0.55)
                    asset.since_pm_hours = 0.0

                # ---- convert planned time into the shift ledger -----------------------
                # Operator-recorded reasons. Exactly one primary reason bucket per shift.
                remaining = planned_min - dt_break
                reasons: dict[str, int] = {}
                if dt_break:
                    reasons["breakdown"] = dt_break

                other = 0
                r = rng.random()
                if r < 0.34:
                    m = int(rng.gauss(18, 8)); other += m; reasons["tool_change"] = m
                if rng.random() < 0.66:
                    m = int(rng.gauss(60, 19)); other += m; reasons["setup"] = m
                if rng.random() < 0.42:
                    m = int(rng.gauss(64, 22)); other += m; reasons["material_wait"] = m
                if rng.random() < 0.30:
                    m = int(rng.gauss(40, 15)); other += m; reasons["no_operator"] = m
                if rng.random() < 0.10:
                    m = int(rng.gauss(19, 8)); other += m; reasons["power"] = m
                if asset.health < 0.45 and rng.random() < 0.30:
                    m = int(rng.gauss(19, 8)); other += m; reasons["quality_hold"] = m
                if pm_planned:
                    reasons["planned_pm"] = 60

                downtime_min = _clamp(dt_break + other, 0, planned_min - 60)
                run_min = planned_min - downtime_min
                # downtime must equal sum of reasons; scale reasons if clamped
                if sum(reasons.values()) != downtime_min:
                    scale = downtime_min / max(1, sum(reasons.values()))
                    reasons = {k: int(v * scale) for k, v in reasons.items()}
                    diff = downtime_min - sum(reasons.values())
                    if reasons:
                        reasons[max(reasons, key=reasons.get)] += diff

                # ---- output & quality ------------------------------------------------
                if asset.ideal_cycle_s > 0:
                    perf = _clamp(rng.gauss(0.795, 0.055) - 0.17 * (1 - asset.health), 0.48, 1.00)
                    units = int((run_min * 60) / (asset.ideal_cycle_s / perf))
                else:
                    units = 0
                reject_pct = asset.base_reject_pct + 5.6 * (1 - asset.health) ** 1.7 + max(0, rng.gauss(0, 0.35))
                rejects = int(round(units * _clamp(reject_pct, 0.1, 18.0) / 100))
                good = units - rejects

                op_note = ""
                if dt_break:
                    op_note = f"Stopped mid-shift, {rng.choice(['abnormal noise','vibration','smell of burnt oil','alarm code 4xx','pressure drop'])} reported"
                elif asset.health < 0.3:
                    op_note = "Running rough, watching it"

                shift_rows.append({
                    "asset_code": asset.code,
                    "production_date": day.isoformat(),
                    "shift": sname,
                    "planned_minutes": planned_min,
                    "downtime_minutes": downtime_min,
                    "downtime_reasons": json.dumps(reasons, separators=(",", ":")),
                    "units_produced": units,
                    "units_rejected": rejects,
                    "ideal_cycle_s": asset.ideal_cycle_s,
                    "operator_note": op_note,
                    "recorded_by": rng.choice(["Supervisor — A. Kulkarni", "Supervisor — S. Jadhav",
                                               "Supervisor — P. Deshmukh", "Supervisor — R. Shinde"]),
                })

    # ---- write ---------------------------------------------------------------
    _write_csv(OUT_DIR / "telemetry.csv", telemetry_rows)
    _write_csv(OUT_DIR / "shift_records.csv", shift_rows)
    _write_csv(OUT_DIR / "fault_truth.csv", [{
        "asset_code": e.asset_code, "detected_at": e.detected_at.isoformat(),
        "component": e.component, "severity": e.severity, "repair_minutes": e.repair_minutes,
        "observable_lead_hours": e.lead_hours} for e in events])
    _write_csv(OUT_DIR / "interventions.csv", interventions)

    meta = {
        "plant": "Sahyadri Precision Components Pvt Ltd",
        "location": "Chakan MIDC, Pune, Maharashtra",
        "segment": "Tier-2 automotive precision machining (bearing housings, caliper brackets, shaft collars)",
        "window_start": START_DATE.isoformat(),
        "window_end": END_DATE.isoformat(),
        "days": DAYS,
        "shifts_per_day": 3,
        "assets": [{
            "code": a.code, "name": a.name, "family": a.family, "line": a.line,
            "ideal_cycle_s": a.ideal_cycle_s, "planned_min_per_shift": a.planned_min_per_shift,
            "commissioned": a.commissioned, "criticality": a.criticality,
            "downtime_cost_per_hour_inr": DOWNTIME_COST_PER_H[a.criticality],
        } for a in ASSETS],
        "counts": {"telemetry": len(telemetry_rows), "shifts": len(shift_rows),
                   "faults": len(events), "interventions": len(interventions)},
        "provenance": "seeded_plant_simulator",
        "provenance_note": (
            "Generated by backend/ml/generate_plant.py (seed 20261210) as a documented, causal "
            "plant simulator so the project is reproducible and the ground truth is known. "
            "Not a real factory's records. Replace via the Data Room importer in a live pilot."
        ),
    }
    (OUT_DIR / "plant_meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def _write_csv(path: Path, rows: list[dict]):
    if not rows:
        path.write_text("")
        return
    keys = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    m = generate()
    print(f"Wrote plant records to {OUT_DIR}")
    print(json.dumps(m["counts"], indent=2))
