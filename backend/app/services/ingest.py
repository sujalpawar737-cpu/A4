"""
Data Room — ingestion, auditing and the reliability gate.

The premise of the whole project is that MSME records are *bad*: late, incomplete,
inconsistent units, duplicate rows, and free-text notes. So the importer's job is not
to be permissive. Its job is to tell the truth about what it received and to refuse
to feed the model when the evidence is too thin.

Three verdicts are returned, and they are genuinely different:
  accepted   — the file can update the twin
  review     — the file is usable for reporting but not for model retraining
  rejected   — the file cannot be trusted (bad schema, no timestamps, empty)

Nothing is silently dropped: every flagged row keeps its line number and the reason.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone

import pandas as pd

from .. import db

# Canonical schema the twin understands
SHIFT_TEMPLATE = ["asset_code", "production_date", "shift", "planned_minutes",
                  "downtime_minutes", "downtime_reasons", "units_produced",
                  "units_rejected", "operator_note"]
TELEMETRY_TEMPLATE = ["asset_code", "recorded_at", "metric", "value"]

ALIASES = {
    "machine": "asset_code", "machine_id": "asset_code", "asset": "asset_code",
    "date": "production_date", "shift_date": "production_date", "day": "production_date",
    "planned": "planned_minutes", "planned_time": "planned_minutes",
    "planned_mins": "planned_minutes",
    "downtime": "downtime_minutes", "dt_min": "downtime_minutes", "idle": "downtime_minutes",
    "produced": "units_produced", "output": "units_produced", "qty": "units_produced",
    "rejected": "units_rejected", "rejects": "units_rejected", "scrap": "units_rejected",
    "cycle": "ideal_cycle_s", "cycle_time": "ideal_cycle_s",
    "reason": "downtime_reasons", "downtime_reason": "downtime_reasons",
    "note": "operator_note", "remarks": "operator_note", "comment": "operator_note",
    "timestamp": "recorded_at", "time": "recorded_at", "datetime": "recorded_at",
    "name": "metric", "parameter": "metric", "sensor": "metric", "reading": "value",
}

REASON_KEYWORDS = {
    "breakdown": ["breakdown", "failure", "down", "trip", "stopped", "bearing", "spindle fault"],
    "tool_change": ["tool change", "toolchange", "insert change", "tool wear"],
    "setup": ["setup", "changeover", "setting", "program change"],
    "material_wait": ["material", "raw material", "waiting for stock", "bar stock"],
    "no_operator": ["operator", "lunch", "tea", "absent", "no man"],
    "quality_hold": ["quality", "rework", "hold", "inspection hold"],
    "planned_pm": ["pm ", "preventive", "service", "scheduled"],
    "power": ["power", "mcb", "electricity", "supply cut"],
}


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _read_any(filename: str, data: bytes) -> pd.DataFrame:
    if filename.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(data), sheet_name=0)
    text = data.decode("utf-8-sig", errors="replace")
    sep = ","
    head = text.split("\n", 1)[0]
    for cand in ("\t", ";", "|"):
        if head.count(cand) > head.count(","):
            sep = cand
    return pd.read_csv(io.StringIO(text), sep=sep)


def _normalise_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    mapped, changes = [], []
    for c in df.columns:
        key = re.sub(r"[^a-z0-9]+", "_", str(c).strip().lower()).strip("_")
        target = ALIASES.get(key, key)
        if target != key:
            changes.append(f"'{c}' → '{target}'")
        mapped.append(target)
    df = df.copy()
    df.columns = mapped
    return df, changes


def classify(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if {"asset_code", "recorded_at", "metric", "value"} <= cols:
        return "telemetry"
    if {"asset_code", "production_date"} <= cols:
        return "shift"
    return "unknown"


def parse_free_text(text: str) -> dict:
    """Rule-based extraction for supervisor notes.

    Deliberately transparent: it returns what it matched and its confidence, and the
    user confirms before anything is written. No black box pretending to be an LLM.
    """
    t = text.lower()
    hits = {}
    for reason, words in REASON_KEYWORDS.items():
        for w in words:
            if w in t:
                hits.setdefault(reason, []).append(w)
    dur = re.search(r"(\d+(?:\.\d+)?)\s*(min|minute|hour|hr|h)\b", t)
    minutes = None
    if dur:
        v = float(dur.group(1))
        minutes = int(v * 60) if dur.group(2) in ("hour", "hr", "h") else int(v)
    minutes = minutes or (60 if hits.get("breakdown") else 20 if hits else None)
    machines = re.findall(r"\b([A-Z]{2,4}-\d{2})\b", text)
    return {
        "asset_code": machines[0] if machines else None,
        "reason": next(iter(hits), None),
        "minutes": minutes,
        "matched_terms": sorted({w for v in hits.values() for w in v}),
        "confidence": ("high" if machines and dur else "medium" if hits else "low"),
        "needs_confirmation": True,
        "text": text,
    }


def audit_and_load(filename: str, data: bytes, kind_hint: str | None = None) -> dict:
    """Runs the full audit and, only if the verdict allows it, loads rows."""
    try:
        df = _read_any(filename, data)
    except Exception as e:
        return _record(filename, data, "unreadable", 0, 0, 0,
                       {"verdict": "rejected", "errors": [f"Could not parse file: {e}"]})
    rows_in = len(df)
    if rows_in == 0:
        return _record(filename, data, kind_hint or "unknown", 0, 0, 0, {
            "verdict": "rejected",
            "errors": ["The file parsed to a header with no data rows underneath it. "
                       "Check that the export actually includes records, and that the "
                       "delimiter is a comma, tab or semicolon."],
            "column_mapping": list(df.columns)})

    df, renames = _normalise_columns(df)
    kind = classify(df)
    flags: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    if kind == "unknown":
        return _record(filename, data, "unknown", rows_in, 0, rows_in, {
            "verdict": "rejected",
            "errors": [f"Unrecognised schema. Columns found: {', '.join(map(str, df.columns))}. "
                       "A shift file needs asset_code + production_date; a telemetry file needs "
                       "asset_code + recorded_at + metric + value."],
            "column_mapping": renames})

    known_assets = {r["code"] for r in db.query("SELECT code FROM assets")}

    if kind == "shift":
        df["production_date"] = pd.to_datetime(df["production_date"], errors="coerce")
        bad_date = df["production_date"].isna()
        for i in df[bad_date].index:
            flags.append({"row": int(i) + 2, "field": "production_date",
                          "issue": "Unparseable date", "action": "row rejected"})
        df = df[~bad_date]
        if "shift" not in df.columns:
            df["shift"] = "A"
        df["shift"] = df["shift"].astype(str).str.strip().str.upper().str[:1]
        bad_shift = ~df["shift"].isin(["A", "B", "C"])
        for i in df[bad_shift].index:
            flags.append({"row": int(i) + 2, "field": "shift", "issue": "Unknown shift label",
                          "action": "defaulted to A"})
        df.loc[bad_shift, "shift"] = "A"

        unknown = ~df["asset_code"].astype(str).isin(known_assets)
        for i in df[unknown].index:
            flags.append({"row": int(i) + 2, "field": "asset_code",
                          "issue": f"Unknown asset '{df.loc[i, 'asset_code']}'",
                          "action": "row rejected"})
        df = df[~unknown]

        dup = df.duplicated(subset=["asset_code", "production_date", "shift"], keep="last")
        for i in df[dup].index:
            flags.append({"row": int(i) + 2, "field": "asset_code+date+shift",
                          "issue": "Duplicate shift record", "action": "kept latest"})
        df = df[~dup]

        for col, default in (("planned_minutes", 440), ("downtime_minutes", 0),
                             ("units_produced", 0), ("units_rejected", 0)):
            if col not in df.columns:
                warnings.append(f"'{col}' absent — filled with {default}.")
                df[col] = default
            df[col] = pd.to_numeric(df[col], errors="coerce")
        neg = (df["downtime_minutes"] < 0) | (df["units_produced"] < 0)
        for i in df[neg].index:
            flags.append({"row": int(i) + 2, "field": "value", "issue": "Negative quantity",
                          "action": "row rejected"})
        df = df[~neg]
        over = df["downtime_minutes"] > df["planned_minutes"]
        for i in df[over].index:
            flags.append({"row": int(i) + 2, "field": "downtime_minutes",
                          "issue": "Downtime exceeds planned time",
                          "action": "capped at planned time"})
        df.loc[over, "downtime_minutes"] = df.loc[over, "planned_minutes"]
        rej_over = df["units_rejected"] > df["units_produced"]
        df.loc[rej_over, "units_rejected"] = df.loc[rej_over, "units_produced"]
        if "downtime_reasons" in df.columns:
            def fix_reason(v):
                if isinstance(v, str) and v.strip().startswith("{"):
                    return v
                if isinstance(v, str) and v.strip():
                    p = parse_free_text(v)
                    return json.dumps({p["reason"] or "breakdown": p["minutes"] or 30})
                return "{}"
            df["downtime_reasons"] = df["downtime_reasons"].apply(fix_reason)
        else:
            df["downtime_reasons"] = df["downtime_minutes"].apply(
                lambda m: json.dumps({"breakdown": int(m)}) if m else "{}")
        if "ideal_cycle_s" not in df.columns:
            cyc = {r["code"]: r["ideal_cycle_s"] for r in db.query("SELECT code, ideal_cycle_s FROM assets")}
            df["ideal_cycle_s"] = df["asset_code"].map(cyc).fillna(0)
        if "operator_note" not in df.columns:
            df["operator_note"] = ""
        df["operator_note"] = df["operator_note"].fillna("").astype(str)

        accepted = len(df)
        verdict = ("accepted" if accepted >= 20 and not flags else
                   "review" if accepted else "rejected")
        if verdict == "accepted":
            rows = [(
                str(r["asset_code"]), pd.Timestamp(r["production_date"]).date().isoformat(),
                str(r["shift"]), int(r["planned_minutes"]), int(r["downtime_minutes"]),
                r["downtime_reasons"], int(r["units_produced"]), int(r["units_rejected"]),
                float(r["ideal_cycle_s"]), r["operator_note"], "Imported file")
                for _, r in df.iterrows()]
            db.executemany(
                "INSERT OR REPLACE INTO shifts (asset_code, production_date, shift, planned_minutes,"
                " downtime_minutes, downtime_reasons, units_produced, units_rejected, ideal_cycle_s,"
                " operator_note, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)

    else:  # telemetry
        df["recorded_at"] = pd.to_datetime(df["recorded_at"], errors="coerce")
        bad = df["recorded_at"].isna()
        for i in df[bad].index:
            flags.append({"row": int(i) + 2, "field": "recorded_at", "issue": "Unparseable time",
                          "action": "row rejected"})
        df = df[~bad]
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        badv = df["value"].isna()
        for i in df[badv].index:
            flags.append({"row": int(i) + 2, "field": "value", "issue": "Non-numeric reading",
                          "action": "row rejected"})
        df = df[~badv]
        unknown = ~df["asset_code"].astype(str).isin(known_assets)
        for i in df[unknown].index:
            flags.append({"row": int(i) + 2, "field": "asset_code", "issue": "Unknown asset",
                          "action": "row rejected"})
        df = df[~unknown]
        accepted = len(df)
        verdict = "accepted" if accepted >= 50 and len(flags) < accepted * 0.1 else "review"
        if verdict == "accepted":
            rows = [(str(r["asset_code"]),
                     pd.Timestamp(r["recorded_at"]).tz_localize(None).isoformat(sep=" "),
                     "A", 0.7, str(r["metric"]), float(r["value"]))
                    for _, r in df.iterrows()]
            db.executemany("INSERT INTO telemetry (asset_code, recorded_at, shift, load_context,"
                           " metric, value) VALUES (?,?,?,?,?,?)", rows)

    report = {
        "verdict": verdict,
        "kind": kind,
        "rows_in": rows_in,
        "rows_accepted": accepted,
        "rows_flagged": len(flags),
        "flags": flags[:60],
        "flag_count": len(flags),
        "column_mapping": renames,
        "warnings": warnings,
        "errors": errors,
        "summary": _summary(verdict, accepted, rows_in, len(flags)),
        "gate": _reliability_gate(kind, accepted, len(flags)),
    }
    return _record(filename, data, kind, rows_in, accepted, len(flags), report)


def _summary(verdict, accepted, rows_in, flagged) -> str:
    if verdict == "accepted":
        return (f"{accepted} of {rows_in} rows passed validation and updated the twin. "
                f"{flagged} rows were flagged and are listed below with their reason.")
    if verdict == "review":
        return (f"{accepted} of {rows_in} rows are usable for reporting, but the file is not "
                f"clean enough to retrain or recalibrate the model. {flagged} rows need attention.")
    return "This file cannot be used. See the errors below — nothing was written to the twin."


def _reliability_gate(kind: str, accepted: int, flagged: int) -> dict:
    """Explicit statement of what this file may and may not be used for."""
    clean_ratio = accepted / max(1, accepted + flagged)
    return {
        "can_report": accepted > 0,
        "can_update_dashboard": accepted > 0 and clean_ratio > 0.8,
        "can_calibrate_model": accepted >= 200 and clean_ratio > 0.95,
        "can_train_new_model": accepted >= 800 and clean_ratio > 0.97,
        "clean_ratio": round(clean_ratio, 3),
        "why": _gate_why(accepted, clean_ratio),
    }


def _gate_why(accepted: int, clean_ratio: float) -> str:
    flagged_pct = round((1 - clean_ratio) * 100)
    if accepted >= 800 and clean_ratio > 0.97:
        return (f"{accepted} clean rows at {flagged_pct}% flagged — a long, consistent history. "
                "This is enough to recalibrate the risk model for this plant.")
    if accepted >= 200 and clean_ratio > 0.95:
        return (f"{accepted} rows at {flagged_pct}% flagged. Enough to refresh the dashboard and "
                "re-estimate condition baselines, but a model retrain wants several uninterrupted "
                "weeks (800+ rows) so the learned normal is not built on a broken period.")
    return (f"{accepted} rows at {flagged_pct}% flagged. Use this for reporting only — the record "
            "is too short or too dirty to change what the model believes is normal.")


def _record(filename, data, kind, rows_in, accepted, flagged, report) -> dict:
    cid = db.execute(
        "INSERT INTO data_imports (filename, kind, rows_in, rows_accepted, rows_flagged, checksum,"
        " created_at, verdict, report_json) VALUES (?,?,?,?,?,?,?,?,?)",
        (filename, kind, rows_in, accepted, flagged, checksum(data), db.now(),
         report.get("verdict", "rejected"), json.dumps(report)))
    return {"import_id": cid, "filename": filename, **report}


def sample_template(kind: str) -> str:
    """The exact CSV a supervisor should send us. Downloadable from the UI."""
    if kind == "shift":
        rows = [SHIFT_TEMPLATE, ["CNC-01", "2026-12-01", "A", 445, 38,
                                 '{"setup":18,"tool_change":20}', 236, 3,
                                 "Setup took longer, new program"]]
    else:
        rows = [TELEMETRY_TEMPLATE, ["CNC-01", "2026-12-01 09:30", "vibration_mm_s", "0.91"]]
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()
