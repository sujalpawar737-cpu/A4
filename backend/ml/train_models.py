"""
AdaptTwin — Model Training & Evaluation
=======================================
Trains the two model families the twin actually uses and writes reproducible
artifacts + metrics. Run from the backend/ directory:

    python ml/train_models.py

MODEL FAMILY 1 — Plant degradation risk (per-asset, on the seeded plant records)
    Question: "In the next 48 operating hours, is this asset likely to stop for an
               unplanned breakdown?"
    Method  : Gradient-boosted trees over *relative* signal features, so the model
              learns "this machine is drifting away from its own normal", not an
              absolute threshold copied from another machine.
    Split   : chronological. First 60 days train, last 30 days test. No shuffling —
              shuffling a degradation target leaks the future into the past and
              inflates scores.
    Metrics : ROC-AUC, PR-AUC (average precision), precision/recall at a threshold
              chosen on the *validation* slice, alert burden per asset-week.

MODEL FAMILY 2 — AI4I 2020 failure-mode classifier (real UCI benchmark, 10,000 rows)
    Question: "Given air/process temperature, speed, torque and tool wear, will this
               machine failure be recorded, and which mode?"
    Method  : Random Forest (multiclass over the 5 documented modes) + a binary
              failure model. Stratified split, reported with a confusion matrix so
              the class imbalance is visible instead of hidden behind accuracy.
    Honest note: AI4I is synthetic. Its numbers are benchmark numbers, not a claim
              about this plant. The app labels it that way.

Both artifacts are saved with their feature list, training window and metrics so
that every prediction in the UI can point back to the exact model that made it.
"""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score, brier_score_loss,
                             confusion_matrix, f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
ART = BASE / "artifacts"
ART.mkdir(exist_ok=True)

ROLL = 3   # samples in a rolling window (each asset samples ~6x/day)


# ===========================================================================
# Feature engineering for the plant records
# ===========================================================================
def load_plant() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    tel = pd.read_csv(DATA / "plant" / "telemetry.csv")
    tel["recorded_at"] = pd.to_datetime(tel["recorded_at"], utc=True).dt.tz_localize(None)
    shifts = pd.read_csv(DATA / "plant" / "shift_records.csv", parse_dates=["production_date"])
    faults = pd.read_csv(DATA / "plant" / "fault_truth.csv")
    faults["detected_at"] = pd.to_datetime(faults["detected_at"], utc=True).dt.tz_localize(None)
    meta = json.loads((DATA / "plant" / "plant_meta.json").read_text())
    return tel, shifts, faults, meta


def build_plant_features(tel: pd.DataFrame, shifts: pd.DataFrame, faults: pd.DataFrame):
    wide = tel.pivot_table(index=["asset_code", "recorded_at"], columns="metric",
                           values="value").reset_index()
    wide = wide.sort_values(["asset_code", "recorded_at"]).reset_index(drop=True)
    metric_cols = [c for c in wide.columns if c not in ("asset_code", "recorded_at")]
    # load_context is carried on telemetry rows; recover it separately
    load = tel.groupby(["asset_code", "recorded_at"])["load_context"].first().reset_index()
    wide = wide.merge(load, on=["asset_code", "recorded_at"], how="left")

    shift_agg = (shifts.sort_values("production_date")
                 .assign(oee_cycle=lambda d: (d.units_produced * d.ideal_cycle_s / 60.0) /
                         (d.planned_minutes - d.downtime_minutes).clip(lower=1))
                 .assign(avail=lambda d: 1 - d.downtime_minutes / d.planned_minutes)
                 .assign(quality=lambda d: 1 - d.units_rejected / d.units_produced.clip(lower=1)))

    out = []
    for asset, g in wide.groupby("asset_code"):
        g = g.reset_index(drop=True)
        # --- learned normal = this machine's TYPICAL level and spread over the window,
        #     computed with median / MAD so a bad week cannot define "normal".
        #     Stored in the artifact, so inference uses exactly the same reference.
        baseline, baseline_sd = {}, {}
        for c in metric_cols:
            col = g[c].astype(float).dropna()
            med = float(col.median()) if len(col) else 0.0
            mad = float((col - med).abs().median()) if len(col) else 0.0
            sd = 1.4826 * mad
            if sd < 1e-6:
                sd = float(col.std() or 1e-6)
            baseline[c] = med
            baseline_sd[c] = max(sd, 1e-6)

        sh = shift_agg[shift_agg.asset_code == asset].reset_index(drop=True)
        f_asset = faults[faults.asset_code == asset].sort_values("detected_at")

        feats = pd.DataFrame(index=g.index)
        feats["asset_code"] = asset
        feats["ts"] = g["recorded_at"]
        feats["load"] = g["load_context"].astype(float).fillna(0.6)

        # ---- scale-free features only --------------------------------------
        # Absolute readings differ so much between asset families (a compressor's
        # motor current has nothing to do with a grinder's spindle load) that raw
        # values let the model memorise *which machine it is looking at* instead of
        # learning "this machine is drifting from its own normal". Every feature below
        # is therefore a deviation, a ratio or a universal operating field.
        zmat = {}
        for c in metric_cols:
            v = g[c].astype(float)
            base, sd = baseline[c], baseline_sd[c]
            z = (v - base) / sd
            zmat[c] = z
            feats[f"{c}_z"] = z
            feats[f"{c}_roll_z"] = ((v.rolling(ROLL, min_periods=1).mean() - base) / sd)
            feats[f"{c}_std_z"] = (v.rolling(ROLL, min_periods=1).std().fillna(0) / sd)
            feats[f"{c}_drift_z"] = (v.diff().fillna(0) / sd)

        if zmat:
            Z = pd.DataFrame(zmat)
            feats["signature_distance"] = np.sqrt((Z ** 2).mean(axis=1))
            feats["max_metric_z"] = Z.abs().max(axis=1)
            feats["metrics_beyond_2sd"] = (Z.abs() > 2).sum(axis=1) / len(zmat)
            feats["n_channels"] = len(zmat)
        else:
            feats["signature_distance"] = 0.0
            feats["max_metric_z"] = 0.0
            feats["metrics_beyond_2sd"] = 0.0
            feats["n_channels"] = 0

        # degradation velocity: a slow drift and a spike both look abnormal, but only
        # the drift predicts a failure 48 h out.
        feats["signature_velocity"] = feats["signature_distance"].diff(2).fillna(0)
        feats["signature_slope"] = (
            feats["signature_distance"].rolling(6, min_periods=2)
            .apply(lambda w: float(np.polyfit(np.arange(len(w)), w, 1)[0]), raw=True).fillna(0))
        feats["health_proxy"] = 1.0 / (1.0 + feats["signature_distance"])
        feats["health_proxy_delta"] = feats["health_proxy"].diff(3).fillna(0)

        # shift-history context: merge the most recent completed shift aggregates
        if len(sh):
            sh_sorted = sh.sort_values("production_date")
            for col in ("avail", "quality", "oee_cycle"):
                feats[f"recent_{col}"] = float(sh_sorted[col].tail(6).mean())
            feats["recent_downtime_min"] = float(sh_sorted.downtime_minutes.tail(6).mean())
            feats["recent_breakdown_min"] = float(
                sh_sorted.downtime_reasons.apply(lambda s: json.loads(s).get("breakdown", 0)).tail(6).mean())
        else:
            for col in ("avail", "quality", "oee_cycle"):
                feats[f"recent_{col}"] = 0.85
            feats["recent_downtime_min"] = 0.0
            feats["recent_breakdown_min"] = 0.0

        # ---- label: an unplanned stop within the next 48 h ------------------
        y = np.zeros(len(g), dtype=int)
        for _, ev in f_asset.iterrows():
            window_start = ev["detected_at"] - pd.Timedelta(hours=48)
            mask = (g["recorded_at"] >= window_start) & (g["recorded_at"] <= ev["detected_at"])
            y[mask.to_numpy()] = 1
        feats["y"] = y

        # ---- RUL: hours to the next fault, only for labelled rows ------------
        rul = np.full(len(g), np.nan)
        for i, ts in enumerate(g["recorded_at"]):
            nxt = f_asset[f_asset["detected_at"] > ts]
            if len(nxt):
                rul[i] = (nxt.iloc[0]["detected_at"] - ts).total_seconds() / 3600
        feats["rul_hours"] = rul
        out.append((feats.copy(), baseline, baseline_sd))

    return out


def train_plant_models():
    tel, shifts, faults, meta = load_plant()
    built = build_plant_features(tel, shifts, faults)

    frames, baselines, sds = [], {}, {}
    for feats, b, sd in built:
        frames.append(feats)
        code = feats.asset_code.iloc[0]
        baselines[code] = b
        sds[code] = sd
    df = pd.concat(frames, ignore_index=True)

    feature_cols = [c for c in df.columns if c not in ("asset_code", "ts", "y", "rul_hours")]
    df = df.sort_values("ts").reset_index(drop=True)

    # chronological split
    split_at = df["ts"].quantile(0.667)
    tr = df[df["ts"] <= split_at]
    te = df[df["ts"] > split_at]
    # validation slice = last 20% of train, used only to pick the alert threshold
    val_cut = tr["ts"].quantile(0.8)
    fit, val = tr[tr["ts"] <= val_cut], tr[tr["ts"] > val_cut]

    Xf, yf = fit[feature_cols].fillna(0), fit["y"]
    Xv, yv = val[feature_cols].fillna(0), val["y"]
    Xt, yt = te[feature_cols].fillna(0), te["y"]

    clf = HistGradientBoostingClassifier(
        max_iter=320, learning_rate=0.055, max_depth=4, min_samples_leaf=14,
        l2_regularization=1.2, class_weight="balanced", random_state=7)
    clf.fit(Xf, yf)

    pv = clf.predict_proba(Xv)[:, 1]
    best_thr, best_f1 = 0.5, -1
    for thr in np.linspace(0.05, 0.9, 60):
        f1 = f1_score(yv, (pv >= thr).astype(int), zero_division=0)
        if f1 > best_f1:
            best_f1, best_thr = f1, float(thr)

    pt = clf.predict_proba(Xt)[:, 1]
    yhat = (pt >= best_thr).astype(int)

    # alert burden: how many distinct alert-days per asset-week on test
    te2 = te.copy()
    te2["pred"] = yhat
    te2["week"] = te2["ts"].dt.isocalendar().week
    # Raw model burden...
    alerts = te2.groupby(["asset_code", "week"])["pred"].sum().sum()
    asset_weeks = te2.groupby(["asset_code", "week"]).ngroups
    alert_burden_raw = float(alerts / max(1, asset_weeks))
    # ...and the burden after the production alert policy is applied
    # (2 consecutive samples above threshold + 24h per-asset cooldown, see services/risk.py)
    gated = []
    for asset, gg in te2.groupby("asset_code"):
        last_alert = None
        streak = 0
        for _, row in gg.iterrows():
            streak = streak + 1 if row["pred"] else 0
            if streak >= 2 and (last_alert is None or (row["ts"] - last_alert) > pd.Timedelta(hours=24)):
                gated.append((asset, row["ts"]))
                last_alert = row["ts"]
    gated_weeks = max(1, te2.groupby(["asset_code", "week"]).ngroups)
    alert_burden = round(len(gated) / gated_weeks, 2)

    # detection lead time: for each true fault in the test window, the earliest
    # predicted alert that falls inside its 48 h pre-fault window
    lead_hours = []
    gate_set = set(gated)
    for _, ev in faults.iterrows():
        if ev["detected_at"] <= split_at:
            continue
        cand = [(a, t) for (a, t) in gate_set if a == ev["asset_code"]]
        sub = pd.DataFrame(cand, columns=["asset_code", "ts"])
        sub = sub[(sub["ts"] >= ev["detected_at"] - pd.Timedelta(hours=48)) &
                  (sub["ts"] <= ev["detected_at"])]
        if len(sub):
            lead_hours.append((ev["detected_at"] - sub["ts"].min()).total_seconds() / 3600)

    plant_metrics = {
        "model": "HistGradientBoostingClassifier",
        "target": "unplanned breakdown within next 48 operating hours",
        "train_window": [str(df["ts"].min().date()), str(split_at.date())],
        "test_window": [str(te["ts"].min().date()), str(te["ts"].max().date())],
        "n_train": int(len(fit)), "n_val": int(len(val)), "n_test": int(len(te)),
        "base_rate_train": round(float(yf.mean()), 4),
        "base_rate_test": round(float(yt.mean()), 4),
        "roc_auc": round(float(roc_auc_score(yt, pt)), 4),
        "pr_auc": round(float(average_precision_score(yt, pt)), 4),
        "precision": round(float(precision_score(yt, yhat, zero_division=0)), 4),
        "recall": round(float(recall_score(yt, yhat, zero_division=0)), 4),
        "f1": round(float(f1_score(yt, yhat, zero_division=0)), 4),
        "brier": round(float(brier_score_loss(yt, pt)), 4),
        "alert_threshold": round(best_thr, 4),
        "alerts_per_asset_week": alert_burden,
        "alerts_per_asset_week_raw": round(alert_burden_raw, 2),
        "faults_in_test": int(sum(1 for _, e in faults.iterrows() if e["detected_at"] > split_at)),
        "faults_with_warning": len(lead_hours),
        "median_lead_hours": round(float(np.median(lead_hours)), 1) if lead_hours else None,
        "lead_hours": [round(x, 1) for x in lead_hours],
        "confusion_matrix": confusion_matrix(yt, yhat).tolist(),
    }

    # ---- RUL regressor on rows that have a future fault -------------------
    rul_df = df.dropna(subset=["rul_hours"])
    rul_df = rul_df[rul_df["rul_hours"] <= 240]
    rul_pipe = Pipeline([
        ("sc", StandardScaler()),
        ("m", RandomForestClassifier(n_estimators=180, max_depth=7, random_state=11,
                                     class_weight="balanced")),
    ])
    # classify into 3 RUL bands — more honest than a fake-precise point estimate
    bands = np.digitize(rul_df["rul_hours"], [24, 72, 168])   # 0,1,2,3
    rul_pipe.fit(rul_df[feature_cols].fillna(0), bands)
    rul_acc = float(rul_pipe.score(rul_df[feature_cols].fillna(0), bands))
    band_names = ["<24 h", "24-72 h", "72-168 h", ">168 h"]

    # permutation importance on the test slice (stable, model-agnostic)
    from sklearn.inspection import permutation_importance
    pi = permutation_importance(clf, Xt.sample(min(400, len(Xt)), random_state=3),
                                yt.loc[Xt.sample(min(400, len(Xt)), random_state=3).index],
                                n_repeats=6, random_state=5, scoring="roc_auc")
    imp = sorted(zip(feature_cols, pi.importances_mean), key=lambda t: -t[1])[:14]
    plant_metrics["top_features"] = [{"feature": f, "importance": round(float(v), 4)}
                                     for f, v in imp if v > 0]

    joblib.dump({
        "clf": clf, "rul": rul_pipe, "feature_cols": feature_cols,
        "baselines": baselines, "baseline_sd": sds, "threshold": best_thr,
        "rul_bands": band_names, "rul_train_accuracy": rul_acc,
        "metrics": plant_metrics, "trained_on": "seeded_plant_simulator",
    }, ART / "plant_risk.joblib")
    (ART / "plant_metrics.json").write_text(json.dumps(plant_metrics, indent=2))
    print("PLANT MODEL:", json.dumps({k: plant_metrics[k] for k in
          ("roc_auc", "pr_auc", "precision", "recall", "f1", "alert_threshold",
           "alerts_per_asset_week", "faults_in_test", "faults_with_warning",
           "median_lead_hours")}, indent=2))
    return plant_metrics


# ===========================================================================
# AI4I 2020 — real UCI benchmark
# ===========================================================================
AI4I_COLS = {
    "Air temperature [K]": "air_temp", "Process temperature [K]": "process_temp",
    "Rotational speed [rpm]": "rpm", "Torque [Nm]": "torque", "Tool wear [min]": "tool_wear",
}
MODES = {"TWF": "Tool wear failure", "HDF": "Heat dissipation failure",
         "PWF": "Power failure", "OSF": "Overstrain failure", "RNF": "Random failure"}


def train_ai4i():
    raw = DATA / "benchmark" / "ai4i2020.csv"
    df = pd.read_csv(raw)
    if "Type" in df.columns:
        df = df.rename(columns=AI4I_COLS)
    df["type_code"] = df["Type"].map({"L": 0, "M": 1, "H": 2}).astype(int)
    # physics-aware derived features: the benchmark's own failure rules depend on these
    df["temp_diff"] = df["process_temp"] - df["air_temp"]
    df["power_w"] = df["torque"] * df["rpm"] * 2 * np.pi / 60
    df["overstrain"] = df["tool_wear"] * df["torque"]
    df["wear_rate"] = df["torque"] / df["rpm"].clip(lower=1)

    feats = ["type_code", "air_temp", "process_temp", "rpm", "torque", "tool_wear",
             "temp_diff", "power_w", "overstrain", "wear_rate"]
    X, y = df[feats], df["Machine failure"]

    from sklearn.model_selection import train_test_split
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.30, stratify=y, random_state=42)

    rf = RandomForestClassifier(n_estimators=320, max_depth=12, min_samples_leaf=2,
                                class_weight="balanced_subsample", random_state=42, n_jobs=-1)
    rf.fit(Xtr, ytr)
    lr = Pipeline([("sc", StandardScaler()), ("m", LogisticRegression(max_iter=2000, class_weight="balanced"))])
    lr.fit(Xtr, ytr)

    res = {}
    for name, model in (("random_forest", rf), ("logistic_regression", lr)):
        p = model.predict_proba(Xte)[:, 1]
        yh = (p >= 0.5).astype(int)
        res[name] = {
            "accuracy": round(float(accuracy_score(yte, yh)), 4),
            "precision": round(float(precision_score(yte, yh, zero_division=0)), 4),
            "recall": round(float(recall_score(yte, yh, zero_division=0)), 4),
            "f1": round(float(f1_score(yte, yh, zero_division=0)), 4),
            "roc_auc": round(float(roc_auc_score(yte, p)), 4),
            "pr_auc": round(float(average_precision_score(yte, p)), 4),
            "brier": round(float(brier_score_loss(yte, p)), 4),
        }
    prf = res["random_forest"]
    yh = (rf.predict_proba(Xte)[:, 1] >= 0.5).astype(int)

    # multiclass failure mode (6 classes: none + 5 modes)
    mode_labels = np.zeros(len(df), dtype=int)
    for i, code in enumerate(MODES):
        mode_labels[df[code].to_numpy() == 1] = i + 1
    Xm_tr, Xm_te, ym_tr, ym_te = train_test_split(X, mode_labels, test_size=0.30,
                                                  random_state=42, stratify=mode_labels)
    mode_clf = RandomForestClassifier(n_estimators=300, max_depth=11, min_samples_leaf=2,
                                      class_weight="balanced_subsample", random_state=42, n_jobs=-1)
    mode_clf.fit(Xm_tr, ym_tr)
    mode_acc = float(accuracy_score(ym_te, mode_clf.predict(Xm_te)))
    mode_per_class = {}
    labels = ["none"] + list(MODES)
    for code_idx, code in enumerate(labels):
        mask = ym_te == code_idx
        if mask.sum():
            mode_per_class[code] = round(float(accuracy_score(ym_te[mask], mode_clf.predict(Xm_te)[mask])), 3)

    # imbalance facts the UI should show rather than hide
    imbalance = {
        "total": int(len(df)), "failures": int(y.sum()),
        "failure_rate_pct": round(float(y.mean() * 100), 2),
        "by_mode": {MODES[k]: int(df[k].sum()) for k in MODES},
    }
    imp = sorted(zip(feats, rf.feature_importances_), key=lambda t: -t[1])

    metrics = {
        "dataset": "AI4I 2020 Predictive Maintenance (UCI ML Repository, ID 601)",
        "provenance": "real public benchmark — synthetic physics-based generator by UCI",
        "rows": int(len(df)), "features": feats, "split": "70/30 stratified",
        "models": res, "selected": "random_forest",
        "confusion_matrix": confusion_matrix(yte, (rf.predict_proba(Xte)[:, 1] >= 0.5).astype(int)).tolist(),
        "failure_mode_accuracy": round(mode_acc, 4),
        "failure_mode_per_class": mode_per_class,
        "feature_importance": [{"feature": f, "importance": round(float(v), 4)} for f, v in imp],
        "imbalance": imbalance,
        "caveat": ("AI4I is a synthetic, rule-generated benchmark. Scores describe performance on "
                   "that benchmark only and must not be read as a promise for a real production line."),
    }
    joblib.dump({"clf": rf, "mode_clf": mode_clf, "features": feats,
                 "modes": MODES, "metrics": metrics}, ART / "ai4i.joblib")
    (ART / "ai4i_metrics.json").write_text(json.dumps(metrics, indent=2))
    print("AI4I:", json.dumps(prf, indent=2))
    return metrics


if __name__ == "__main__":
    (DATA / "benchmark").mkdir(parents=True, exist_ok=True)
    train_plant_models()
    train_ai4i()
    print("\nArtifacts written to", ART)
