# AdaptTwin — Manufacturing Operations Twin

**An adaptive, data-sparse digital twin for MSME factories.**
Built for the case where the factory has no IoT: no vibration sensors on the spindle, no PLC
historian, no MES. Just a shift register in Excel, a machine log somebody remembers to fill in,
and a supervisor's WhatsApp message at 9 pm.

AdaptTwin turns *that* into a working operational twin: measured OEE, condition monitoring,
breakdown risk with an honest confidence gate, a what-if simulator for planning decisions, and a
human-in-the-loop work queue with a full audit trail.

---

## 1. The problem, stated precisely

Large manufacturers run digital twins on continuous sensor streams. An Indian MSME cannot:
the sensors, gateways and integration cost more than the machine's annual maintenance budget.
So the owner manages by instinct, discovers breakdowns when the machine stops, and cannot answer
"what will delaying this repair actually cost me?" with anything but a guess.

The gap is not analytics. **It is that the data is sparse, late, inconsistent and manual** — and
every existing tool assumes the opposite.

### What AdaptTwin does about it

| Layer | What it does | Why it is different |
|---|---|---|
| **Data room** | Audits every uploaded file, flags each bad row with a line number and reason, then states what the file may be used for | Most tools silently "clean" data. Here the audit *is* the feature |
| **Twin engine** | Computes OEE, availability, loss Pareto and downtime cost from the register at request time | Nothing is a stored snapshot; no number is decorative |
| **Risk model** | Gradient-boosted model over **scale-free** deviation features, 48 h horizon, chronological validation | Learns "this machine is drifting from *its own* normal", so one model serves a grinder and a compressor |
| **Reliability gate** | Refuses to predict when history is too thin, and says why | A system that always shows red/green is worse than one that admits ignorance |
| **Scenario lab** | Monte Carlo discrete-event simulation of a shift, 220 replications, P10–P90 spread | Shows the distribution and the assumptions, not one lucky draw |
| **Decision economics** | Expected cost of run-to-failure vs planned intervention, in ₹, with every input printed | Turns a risk score into a rupee decision |
| **Automation** | Scheduler re-evaluates condition every 15 min, applies alert policy, writes work orders | It is an operating system for the plant, not a dashboard you must remember to open |
| **Feedback loop** | Closed alerts are checked against recorded faults; hit rate is reported with its sample size | Measures whether the twin was *right*, not just whether it was accurate |

---

## 2. Verified numbers (not marketing numbers)

Reproduce with `npm run setup:data`. These are the actual artifact values.

### Plant degradation risk — trained on the seeded plant records

| Metric | Value | Reading |
|---|---|---|
| ROC-AUC | **0.896** | Strong for noisy operational data |
| PR-AUC | **0.534** | Against a 12.4% base rate — ~4× better than chance |
| Recall | **0.899** | 90% of pre-failure periods flagged |
| Precision | **0.371** | ~2 in 3 alerts are false positives — a deliberate trade, stated in the UI |
| Alerts per asset-week | **1.85** | After the 2-sample + 24 h cooldown policy (raw model: ~7) |
| Faults with prior warning | **23 / 24** | Recorded breakdowns inside the test window |
| Median warning lead | **33.1 h** | Useful planning window |

Validation is **chronological** (first ~60 days train, last 30 test). No shuffling: shuffling a
degradation target leaks the future into the past and inflates scores dishonestly.

### AI4I 2020 benchmark — real public dataset, explicitly synthetic

| Model | Accuracy | Precision | Recall | ROC-AUC | PR-AUC |
|---|---|---|---|---|---|
| Random forest | 0.991 | 0.951 | 0.765 | 0.987 | 0.886 |
| Logistic regression | — | — | — | — | — |

339 failures in 10,000 rows (3.4%). Accuracy is displayed **next to** the base rate and PR-AUC
specifically so the 99% figure cannot be quoted without context. AI4I is never mixed into the
plant's own numbers; the app labels it *"real public dataset · not plant evidence"*.

---

## 3. Honest provenance

The plant register (12 assets, 3 shifts/day, 90 days, 3,240 shift rows, 31,205 telemetry readings,
63 recorded faults) is produced by `backend/ml/generate_plant.py` — a **documented, seeded, causal
simulator**.

Why: an MSME will not hand 90 days of production registers to a student project before a pilot
agreement exists. So instead of inventing numbers, the generator models the process:

```
latent machine health h(t)
   ├─→ telemetry (vibration, temperature, load, pressure…)
   ├─→ breakdown probability ──→ downtime minutes
   ├─→ cycle-time stretch & reject rate
   └─→ OEE = Availability × Performance × Quality
```

Because the ground truth is kept, the project can be validated on things a real factory usually
cannot measure: **detection lead time, false-alert burden, and whether the alert preceded the stop.**

Every row is tagged `source = 'seeded_plant_simulator'` in the database and shown as
**"Simulated records"** in the top bar of every screen. The Data Room importer replaces it in a
pilot and nothing downstream changes.

Realistic consequences of the causal model, which the UI then surfaces truthfully:

* Plant OEE lands at **53–58%** — the band Indian job-shops actually report, not a flattering 85%.
* Machines that keep running while degrading fail **less often but harder**: 21 of 63 faults are
  `major`, with repairs up to 340 minutes.
* Availability ~80%, Performance ~72%, Quality ~96% — each loss traced to a stated reason.

---

## 4. Architecture

```
React 18 + Vite  ──/api──▶  FastAPI  ──▶  twin engine (OEE, risk, simulation, economics)
   Recharts                  │            ingest engine (audit, gate, note parsing)
   CSS Grid/Flex             │            policy loop (scheduler, alert dedupe, work orders)
                             ▼
                      SQLite (stdlib)  +  joblib artifacts
                      ── swap db.py for PostgreSQL/Supabase; no route changes
```

**Why not Firebase/Supabase on day one.** The relationships that matter are
`asset → dataset → model version → prediction → alert → work order → decision`. That is a
relational graph with an audit requirement, so it belongs in SQL. The whole backend is written so
that `db.py` is the only file that changes when moving to PostgreSQL. Credentials never touch the
frontend.

**Why the frontend never computes a business number.** It renders JSON. Every OEE, every cost,
every risk score comes from the API, so the displayed value and the auditable value cannot drift.

### Running it

```bash
npm install
npm run setup:data      # generate plant records → train models → seed DB
npm run backend         # FastAPI on :8000
npm run dev             # Vite on :5173, proxies /api to :8000
```

Open `http://localhost:5173`. A demo opens on a live plant with an open alert and a work queue.

---

## 5. What each screen answers

| Screen | The question it answers |
|---|---|
| **Plant overview** | What is happening, where is the constraint, where does lost time actually go? |
| **Assets** | Which machines exist, how critical are they, which one is drifting? |
| **Asset detail** | Why is this machine flagged? Show me the channels, the σ values, the maths, the money. |
| **Alerts & work** | What needs a person, what is the evidence, what was done, and was the twin right? |
| **Scenario lab** | If I book a 45-minute window, or override and keep running, what does that cost? |
| **Models** | What are the metrics *including the uncomfortable ones*, and why these features? |
| **Data room** | Is my spreadsheet usable, which rows are broken, and what am I allowed to do with it? |
| **Trust & audit** | Why should anyone believe this, and where does it not know? |

### Four details that make it a system rather than a demo

1. **The reliability gate is enforced server-side.** Under 40 telemetry samples, `/risk` returns
   `prediction unavailable` with a reason. The UI shows the reason, not a placeholder number.
2. **Alert policy is a real policy.** Two consecutive samples above threshold + 24 h per-asset
   cooldown. It cuts alert volume from ~7 to ~1.85 per asset-week, and the Models page reports both
   numbers so the cost of the policy is visible.
3. **The simulator is causal, not a formula.** Stops are drawn from each asset's own recorded
   inter-arrival and duration distributions. A planned PM stop multiplies that asset's breakdown
   rate by 0.20; a manager override multiplies it by 1.35. That is the mechanism, printed in
   `assumptions` on every run.
4. **The backtest is labelled a backtest.** A fresh install has no live alert history, so
   `seed.py` reconstructs what the policy would have raised before each recorded fault. It appears
   as `backtest` badges, never as evidence a human acted. Live hit rate is tracked separately.

---

## 6. Repository map

```
backend/
  ml/generate_plant.py      causal plant simulator (seed 20261210, reproducible)
  ml/train_models.py        both model families + evaluation + permutation importance
  app/db.py                 schema + audit-trail helpers (swap this for Postgres)
  app/services/twin.py      OEE, asset state, risk, simulation, decision economics
  app/services/ingest.py    file audit, reliability gate, note parser
  app/api.py                HTTP surface
  app/main.py               FastAPI app + background condition monitor
  app/seed.py               load records, model registry, backtest, starting backlog
  data/plant/*.csv          generated records (regenerable, committed for reproducibility)
  data/benchmark/ai4i2020.csv  real UCI dataset
  artifacts/                trained models + metrics JSON (regenerable)
frontend/src/
  styles/base.css           design system
  ui.jsx                    formatting, primitives, fetch hook
  pages/                    eight screens
backend/tests/test_system.py  30 behavioural checks against a running API
backend/smoke_test.mjs     renders every screen headlessly and reports console errors
docs/METHOD.md             methodology, evaluation design, limitations
docs/RESEARCH.md           literature positioning + what is genuinely new
docs/DEMO.md               10-minute walkthrough + the questions you will be asked
```

---

## 7. Limitations — stated before anyone asks

1. **Records are simulated.** Reproducible, causal, ground-truth-known — and not a customer's data.
   That is exactly what the Data Room importer exists to fix in a pilot.
2. **No component-level diagnosis.** The model estimates *stop probability*, never "the bearing
   will fail". The UI never names a failed part.
3. **Precision is 0.371.** Roughly two in three alerts are followed by no breakdown. Deliberate:
   an inspection costs a fraction of an unplanned stop. Printed on the Trust page.
4. **Expected values are not guarantees.** The repair-vs-run card is an expected value with its
   inputs shown, assuming roughly constant risk across the window.
5. **One plant, one segment.** Tier-2 automotive precision machining. Another segment needs its own
   register to calibrate the simulator.
6. **No write path to machines.** AdaptTwin recommends; a human decides. There is no PLC
   integration and no auto-execution of maintenance.

---

## 8. Verification

```bash
cd backend && python3 -m tests.test_system   # 30/30 behavioural checks
npm run smoke                                # every screen renders, no console errors
```

The behavioural checks are written as promises, not coverage: *"OEE equals A × P × Q for
every production asset"*, *"a large visible drift produces a non-trivial risk score"*,
*"closing an alert without a reason is refused"*, *"messy file is downgraded to review, not
silently accepted"*. Two real defects were found and fixed this way — a trust score that
could exceed 100, and the zero-fill feature bug described in `METHOD.md §3`.

## 9. Stack

React 18 · Vite 6 · Recharts · FastAPI · scikit-learn · pandas · SQLite · joblib

No paid services, no cloud account, no API keys. `npm install && npm run setup:data && npm run dev`
is the whole setup.
