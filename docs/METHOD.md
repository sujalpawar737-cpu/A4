# Methodology

This document is the defensible part of the project. It explains what was measured, how, and
which conclusions the numbers do and do not support.

---

## 1. Problem framing

**Research question.**
How effectively can sparse, late and inconsistently recorded factory data be converted into
operational decisions — maintenance prioritisation, constraint identification and planning
scenarios — without installing new sensor hardware?

Two things follow from how that is phrased:

1. The output must be a **decision**, not a chart. Every screen ends in an action with a cost.
2. The limiting factor is **data quality**, so data quality must be measured, displayed and
   enforced — not assumed away by a cleaning script.

---

## 2. The plant model

Domain: tier-2 automotive precision machining. A small plant in Chakan MIDC, Pune — the kind of
unit that machines bearing housings, caliper brackets and shaft collars for a tier-1 supplier.

| Asset | Family | Line | Criticality | ₹/h downtime |
|---|---|---|---|---|
| CNC-01/02/03 | CNC turning | A | A / A / A | 18,500 |
| VMC-01/02 | Machining centre | B | A / B | 18,500 / 11,200 |
| GRD-01/02 | Cylindrical grinding | C | B / B | 11,200 |
| CMP-01/02 | Screw compressors | Utility | A / B | 18,500 / 11,200 |
| CHL-01 | Chiller | Utility | B | 11,200 |
| CMM-01 | Metrology | Inspection | C | 5,400 |
| PKS-01 | Packaging | Dispatch | C | 5,400 |

Twelve assets, three shifts (6–14, 14–22, 22–06), 90 days. Production assets have a planned time
of 430–445 minutes per shift; utility assets run 420–480.

### The causal chain

```
machine health h(t)  ──▶  sensor symptoms  ──▶  stop probability  ──▶  downtime minutes
        │                                                                    │
        └──────────▶ cycle-time stretch ──▶ performance loss                 │
        └──────────▶ reject rate ─────────▶ quality loss ◀───────────────────┘
                                                    │
                                              OEE = A × P × Q
```

Health decays with run-hours and load. Two mechanisms operate:

* **Slow wear** — a gradual OEE erosion that a good operator notices but nobody records.
* **Fault incubation** — a defect starts (bearing spall, valve leak, seal bind) and makes health
  fall faster and faster until it fails. This is what makes prognostics possible at all.

Additionally, a machine in genuinely bad condition is sometimes *deliberately* kept running
because the shift target is today. That is modelled explicitly: below health 0.28 there is a 7.5%
per-shift chance of a deferred failure, which is longer and more damaging than an early repair.
It produces the 21-of-63 "major" fault share and it is exactly the behaviour a real MSME exhibits.

### What the ledger records

Per shift: planned minutes, downtime minutes, downtime broken down by reason
(`breakdown`, `tool_change`, `setup`, `material_wait`, `no_operator`, `quality_hold`,
`planned_pm`, `power`), units produced, units rejected, ideal cycle time, operator note, and the
supervisor's name.

Downtime is always reconciled: the reason buckets sum exactly to the downtime total. That
constraint matters — it is the difference between a register and a story.

---

## 3. Feature design

The central modelling decision.

Absolute readings cannot be pooled across asset families: a compressor's motor current has no
relationship to a grinder's spindle load, and their units differ. A model trained on raw values
will learn **which machine it is looking at** instead of **how that machine is behaving**, and it
will fail the moment a new machine is added.

Every feature is therefore scale-free:

| Family | Example | Purpose |
|---|---|---|
| Deviation (σ) | `vibration_mm_s_z` | how far this reading is from *this machine's* typical level |
| Rolling deviation | `vibration_mm_s_roll_z` | the same, averaged over 3 samples — suppresses single bad readings |
| Spread | `vibration_mm_s_std_z` | volatility growth, itself an early warning |
| First difference | `vibration_mm_s_drift_z` | direction and rate of movement |
| Composite | `signature_distance`, `max_metric_z`, `metrics_beyond_2sd` | how far the *whole* signature has moved |
| Trend | `signature_velocity`, `signature_slope` | a slow drift and a spike both look abnormal; only the drift predicts a stop 48 h out |
| Shift context | `recent_avail`, `recent_breakdown_min` | production history is evidence about condition |

**Learned normal.** For each channel, the reference is the **median** of that machine's window and
the spread is the **MAD scaled by 1.4826** (a robust σ). Not the mean and standard deviation of the
first week: if the machine happens to be failing in week one, a mean-based baseline defines
"failing" as normal, and the model then calls a healthy machine abnormal. This exact bug was hit
during development — the fix moved ROC-AUC from 0.878 to 0.914 and removed a case where a machine
with 7.5σ of visible deviation was scored *healthy*.

---

## 4. Target and validation

**Target.** 1 if an unplanned stop occurs within the next 48 operating hours.

**Split.** Chronological. First ~60 days train; last 30 days test. The last 20% of the training
period is held out purely to choose the alert threshold — never the test period.

Why not k-fold: a degradation label is autocorrelated. Shuffling puts a sample from 20 minutes
before a fault in the training set and one from 10 minutes before it in the test set. The model
memorises and the score inflates. Chronological splitting is the only honest option, and it is
also the deployment condition.

**Threshold selection.** Sweep precision/recall on the validation slice, maximise F1, and freeze
the threshold in the artifact. The chosen value (≈0.15) is then used literally by the live policy,
so the reported metrics and the live behaviour describe the same system.

---

## 5. Evaluation

### Chosen metrics and why

| Metric | Why it is here | Why not something else |
|---|---|---|
| ROC-AUC | Ranking quality, threshold-free | Accuracy is meaningless at a 12% base rate |
| PR-AUC | The honest metric for rare events | — |
| Recall | A missed failure is expensive | — |
| Precision | Determines whether technicians trust the screen | — |
| Brier score | Are the probabilities calibrated, or just ordered? | — |
| Alerts per asset-week | Operational cost of the system | A model can be accurate and unusable |
| Median lead time | The planning window it actually buys | — |

### The alert policy, and why it is part of the model

Raw model output produced **~7 alerts per asset-week**. That is a system a supervisor will mute by
Friday. Two rules cut it to **1.85**:

1. **Sustained condition** — two consecutive samples above threshold. A single sample is usually a
   heavy cut or a bad reading.
2. **24-hour cooldown per asset** — one open alert at a time. Stops the same condition filling the
   queue.

Both numbers are reported in the UI (`alerts_per_asset_week` and `alerts_per_asset_week_raw`), so
the cost of the policy is visible rather than hidden.

### Results (reproducible: `python ml/train_models.py`)

```
ROC-AUC 0.896 · PR-AUC 0.534 · Recall 0.899 · Precision 0.371 · F1 0.525
Brier 0.043 · Alerts/asset-week 1.85 (raw 7.3) · 23/24 faults warned · median lead 33.1 h
```

**How to read precision 0.371 honestly.** Two in three alerts are followed by no breakdown inside
48 hours. That is deliberate: an inspection costs roughly 30 minutes of a fitter's time; an
unplanned stop at CNC-01 costs ₹18,500 per hour plus scrap. The ratio justifies the trade, and both
the number and the reasoning are printed on the Models and Trust pages rather than buried.

---

## 6. Simulation

The Scenario Lab is a **Monte Carlo discrete-event model**, not a formula.

Per replication:
1. Draw the number of stops per reason from a Poisson with the asset's own observed rate per shift.
2. Draw each stop's duration from a Gaussian fitted to that reason's observed durations (clipped to
   physically possible bounds).
3. Place stops in the shift, add any planned maintenance window.
4. Advance 5 minutes at a time; accumulate run time, downtime and good pieces.
5. Repeat **220 times**.

Reported: median, P10, P90, probability of a breakdown, probability of missing the order, and a
histogram of outcomes.

**Intervention mechanism, stated not hidden.**
* A planned PM / repair pre-empts the breakdown stream → breakdown rate × 0.20.
* A manager override ("keep running to hit the order") → breakdown rate × 1.35.
* Higher current risk raises the simulated breakdown rate, so a scenario inherits the machine's real
  condition instead of assuming a healthy machine.

Every run echoes `assumptions` back into the UI. If the assumptions cannot be defended, the number
should not be quoted — so they are always one scroll away.

---

## 7. Decision economics

```
E[cost | run to failure] = P(fail in window) × [downtime_h × ₹/h × severity_multiplier + scrap]
E[cost | planned window] = (planned_min / 60) × ₹/h + window_penalty
```

`P(fail in window) = 1 − (1 − p_48h)^(window_hours / 48)`, capped at 0.95, assuming roughly constant
risk. `severity_multiplier` and `scrap_cost` come from that asset's own fault history.

The recommendation threshold is deliberately conservative: schedule only when the expected saving
exceeds 25% of the planned cost. The output is labelled an **expected value**, with every input
printed, and explicitly not a guarantee.

---

## 8. Data-quality gate

Three distinct verdicts, because they mean three different things:

| Verdict | Meaning |
|---|---|
| `accepted` | Clean enough to update the twin and recalibrate baselines |
| `review` | Usable for reporting, **not** for changing what the model believes is normal |
| `rejected` | Not trustworthy; nothing was written |

Per-file capability gate:

| Capability | Requires |
|---|---|
| Report | ≥ 1 accepted row |
| Update dashboard | > 80% clean rows |
| Calibrate condition baselines | ≥ 200 rows, > 95% clean |
| Retrain the risk model | ≥ 800 rows, > 97% clean |

Nothing is silently dropped: each excluded or corrected row keeps its line number, field, issue and
the action taken. Example from a deliberately messy test file:

```
line 5  production_date              Unparseable date              → row rejected
line 4  asset_code                   Unknown asset 'CNC-99'        → row rejected
line 2  asset_code+date+shift        Duplicate shift record        → kept latest
line 7  value                        Negative quantity             → row rejected
line 6  downtime_minutes             Downtime exceeds planned time → capped at planned time
```

Column aliases are recognised (`Machine ID`, `Date`, `Produced`, `Rejected`, `Remarks`, …), so a
supervisor's existing sheet usually imports without being reformatted first. That is the difference
between a system that gets used and one that does not.

---

## 9. Automation and the feedback loop

* A background task re-evaluates every asset every 15 minutes (`ADAPTTWIN_MONITOR_SECONDS`), applies
  the alert policy and writes work orders. The same function is exposed as `POST /alerts/refresh` so
  a reviewer can trigger it and see exactly what it did.
* Closing an alert **requires a written reason** (HTTP 422 otherwise). The reason is both the audit
  record and the feedback signal.
* The feedback loop checks each closed live alert against the recorded fault table: did a fault occur
  inside the alert horizon? Hit rate is reported **with its sample size**, because a 2-of-2 hit rate
  is not evidence.
* A fresh install has no live history, so `seed.py` reconstructs (and labels) a **backtest**: for each
  fault in the last 30 days, would the policy have raised an alert inside the 48 h before it? It
  appears in the UI with `backtest` badges and is never presented as a human decision.

---

## 10. Reference implementation decisions

| Decision | Rationale |
|---|---|
| No login | A single-plant demo with an audit trail is more honest than a fake auth screen. Organisation separation is a `db.py` change, and is listed as future work rather than faked |
| SQLite | Zero setup, and the schema is already relational with foreign-key intent. One file to swap for PostgreSQL |
| No LLM in the note parser | A rule-based parser can show *which words matched*. A black box cannot, and this must be auditable |
| Recharts over D3 | The charts must be readable at 7 am on a shop-floor monitor, not expressive |
| Model artifacts in `joblib` | Versioned on disk so a prediction can always name the model that produced it |

---

## 11. Threats to validity

| Threat | Mitigation | Residual risk |
|---|---|---|
| Simulated records inflate model quality | Label everywhere; ground truth kept so *lead time* is measurable, which a real plant cannot easily do | High — a pilot on real registers is required before any claim of field performance |
| Feature leakage through shift aggregates | Shift aggregates use only completed shifts; verification is by chronological split | Low |
| Regime shift on a new machine | All features are per-asset deviations with robust baselines | Medium — a new asset needs ~40 samples before it gets a prediction, by design |
| Overfitting the alert policy to this plant | Policy constants are reported with their effect on volume, so they can be tuned per site | Medium |
| Precision too low for floor acceptance | Explicit trade-off argument (inspection vs failure cost), printed in the UI | Medium — the pilot's hit-rate panel is how this gets settled with data |
