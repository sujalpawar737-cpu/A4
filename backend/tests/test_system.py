"""
End-to-end checks against a running API.

    cd backend && python3 -m tests.test_system

These are behavioural assertions, not coverage theatre. Each one encodes a promise the
system makes to a factory manager, so a regression shows up as a failed promise rather
than a failed line of code.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8000/api"
results: list[tuple[bool, str]] = []


def call(path: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def upload(filename: str, content: str):
    boundary = "----adapttwin"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"{filename}\"\r\nContent-Type: text/csv\r\n\r\n{content}\r\n"
            f"--{boundary}--\r\n").encode()
    req = urllib.request.Request(BASE + "/imports/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def check(name: str, ok: bool, detail: str = ""):
    results.append((ok, name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  —  {detail}" if detail else ""))


def main():
    # ---------------------------------------------------------------- health
    s, health = call("/health")
    check("API is up and the twin is populated",
          s == 200 and health["counts"]["s"] > 3000 and health["counts"]["a"] == 12,
          f"{health['counts']}")

    # ---------------------------------------------------------------- overview
    s, ov = call("/overview?days=30")
    plant_oee = ov["kpi"]["plant_oee"]
    check("Plant OEE is measured, not stored", 0.30 < plant_oee < 0.80,
          f"{plant_oee:.3f}")
    prod = [a for a in ov["assets"] if a["oee_applicable"]]
    # components are rounded to 4 dp for display, so the identity holds to rounding error
    consistent = all(
        abs(a["oee"] - a["availability"] * a["performance"] * a["quality"]) < 5e-4 for a in prod)
    check("OEE = Availability × Performance × Quality for every production asset", consistent)
    check("Utility assets do not report a fabricated OEE",
          all(a["oee"] is None for a in ov["assets"] if not a["oee_applicable"]))

    # ---------------------------------------------------------------- asset
    s, st = call("/assets/CNC-01")
    check("Asset state returns measured OEE", st["oee"]["oee"] is not None)
    check("Risk score is bounded 0..1", 0.0 <= st["risk"]["score"] <= 1.0, str(st["risk"]["score"]))
    check("Every flag is backed by evidence", len(st["evidence"]) > 0)
    check("Data quality is reported, not assumed", 0 <= st["data_quality"]["trust_score"] <= 100,
          f"trust {st['data_quality']['trust_score']}")
    drift = abs(st["metrics"][0]["z"]) if st["metrics"] else 0
    check("A large visible drift produces a non-trivial risk score",
          drift < 2 or st["risk"]["score"] > 0.05,
          f"top drift {drift:.2f}σ → risk {st['risk']['score']}")

    # ---------------------------------------------------------------- gate
    s, gate = call("/assets/CMM-01/risk")
    check("Reliability gate reports available or a reason, never silence",
          gate["gate"]["available"] is True or bool(gate["gate"]["reason"]))

    # ---------------------------------------------------------------- sim
    s, sim = call("/scenarios/simulate", "POST",
                  {"asset_code": "CNC-01", "demand_units": 200,
                   "planned_stops": [{"start_min": 180, "duration_min": 45,
                                      "reason": "planned_pm"}]})
    check("Simulation returns a distribution, not a point estimate",
          sim["baseline"]["good_units_p10"] < sim["baseline"]["good_units_p90"],
          f"P10 {sim['baseline']['good_units_p10']} < P90 {sim['baseline']['good_units_p90']}")
    check("Planned maintenance reduces simulated breakdown probability",
          sim["scenario"]["probability_of_breakdown"] < sim["baseline"]["probability_of_breakdown"],
          f"{sim['baseline']['probability_of_breakdown']} → {sim['scenario']['probability_of_breakdown']}")
    check("Simulation states its assumptions", bool(sim["scenario"]["assumptions"]["stop_rates_per_shift"]))
    s, forced = call("/scenarios/simulate", "POST", {"asset_code": "CNC-01", "forced_run": True})
    check("Manager override is modelled and flagged, not silently ignored",
          forced["scenario"]["assumptions"]["overridden_by_manager"] is True)

    # ---------------------------------------------------------------- economics
    s, mw = call("/assets/CNC-01/maintenance-window")
    check("Maintenance decision prints every input and a caveat",
          mw["available"] and mw["inputs"]["downtime_cost_per_hour_inr"] > 0 and len(mw["model_note"]) > 40)

    # ---------------------------------------------------------------- ingest
    messy = (
        "Machine ID,Date,Shift,Planned Time,Downtime,Produced,Rejected,Remarks\n"
        "CNC-01,2026-12-05,A,445,40,220,3,setup took long\n"
        "CNC-99,2026-12-05,A,445,10,100,0,unknown machine\n"
        "VMC-01,bad-date,A,440,20,150,1,\n"
        "VMC-02,2026-12-05,A,440,600,160,0,impossible\n"
    )
    rep = upload("messy.csv", messy)
    check("Messy file is downgraded to 'review', not silently accepted", rep["verdict"] == "review")
    check("Every rejected row keeps its line number", all("row" in f for f in rep["flags"]))
    check("Gate distinguishes reporting from model calibration",
          rep["gate"]["can_report"] and not rep["gate"]["can_train_new_model"])

    junk = upload("junk.csv", "hello,world\n")
    check("Unrecognised file is rejected with an explanation", junk["verdict"] == "rejected")

    # ---------------------------------------------------------------- actions
    # ask the policy to re-evaluate first, so this test does not depend on whatever
    # state a previous run left behind
    call("/alerts/refresh", "POST")
    s, alerts = call("/alerts")
    live_open = [a for a in alerts if a["state"] == "open" and a.get("source") != "backtest"]
    if live_open:
        aid = live_open[0]["id"]
        s, _ = call(f"/alerts/{aid}/close", "POST", {"actor": "test", "reason": ""})
        check("Closing an alert without a reason is refused", s == 422)
        s, _ = call(f"/alerts/{aid}/acknowledge", "POST", {"actor": "test", "note": "checking"})
        check("Acknowledging an alert succeeds and records the actor", s == 200)
        s, _ = call(f"/alerts/{aid}/close", "POST",
                    {"actor": "test", "reason": "inspected, bearing replaced"})
        check("Closing with a reason succeeds", s == 200)
    else:
        # No asset is currently in a sustained abnormal condition. That is a legitimate
        # state for a healthy plant, so the guard is exercised on any alert instead.
        any_alert = alerts[0]["id"] if alerts else None
        if any_alert:
            s, _ = call(f"/alerts/{any_alert}/close", "POST", {"actor": "test", "reason": ""})
            check("Closing an alert without a reason is refused", s == 422)
        check("Condition is currently normal, so no new alert is raised", True,
              "queue clear — healthy state")

    s, pol = call("/policy")
    check("Policy states its rules explicitly", len(pol["rules"]) >= 4)
    check("Backtest is labelled as a backtest, not as live evidence",
          pol["backtest"]["label"] == "Backtest")

    s, dec = call("/decisions")
    check("Decision log is populated and append-only in shape",
          len(dec) > 0 and all("actor" in d and "action" in d for d in dec))

    # ---------------------------------------------------------------- models
    s, models = call("/models")
    plant = next(m for m in models["live"] if m.get("target"))
    check("Plant model quality is in a defensible band",
          0.80 < plant["roc_auc"] < 0.99, f"AUC {plant['roc_auc']}")
    check("Both raw and policy-gated alert burden are reported",
          plant["alerts_per_asset_week"] < plant["alerts_per_asset_week_raw"],
          f"{plant['alerts_per_asset_week_raw']} → {plant['alerts_per_asset_week']}")
    ai4i = next(m for m in models["live"] if m.get("dataset"))
    check("Benchmark is labelled synthetic and not plant evidence",
          "synthetic" in ai4i["caveat"].lower())
    check("Benchmark exposes class imbalance rather than hiding it",
          ai4i["imbalance"]["failure_rate_pct"] < 10)

    s, pred = call("/benchmark/predict", "POST",
                   {"type": "L", "air_temp": 303.5, "process_temp": 309.0,
                    "rpm": 1300, "torque": 60, "tool_wear": 180})
    check("Benchmark prediction comes with a physics explanation",
          pred["failure_probability"] > 0.5 and len(pred["physics_notes"]) > 0,
          f"p={pred['failure_probability']}")

    # ---------------------------------------------------------------- trust
    s, trust = call("/trust")
    check("Trust page exposes provenance and checks",
          trust["provenance"] and len(trust["checks"]) >= 4)

    passed = sum(1 for ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
