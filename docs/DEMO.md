# Demonstration script

A 10-minute walkthrough that survives a skeptical external examiner. Every claim below is
something the running system produces, not something printed in a slide.

---

## Before you start (2 minutes, offline check)

```bash
npm install
npm run setup:data      # ~40 s: generate records → train both models → seed the DB
npm run backend         # terminal 1 — FastAPI on :8000
npm run dev             # terminal 2 — app on :5173
```

Optional integrity check, with both servers running:

```bash
cd backend && python3 -m tests.test_system     # 30/30 behavioural checks
```

If anything fails here, do not present. Fix it.

---

## The narrative in one line

> *"A factory with no sensors still has records. We turn those records into decisions —
> and we tell you when the records are too weak to support a decision."*

---

## 0:00 — Open on the plant (Overview)

Say: **"This is Sahyadri Precision, a tier-2 automotive machining shop in Chakan. Twelve
machines, three shifts, ninety days. No IoT, no PLC."**

Point at the top bar: **"Simulated records"**. Own it immediately, before anyone asks.

* **Plant OEE is 55.9%.** Hover the `?` — it is the product of three *measured* ratios.
  Ask them to check one row in the table: availability × performance × quality = OEE.
* **Compressors show "utility"** rather than a fabricated OEE. That is a design decision,
  not an oversight.
* Point at the loss Pareto: *"Breakdown is only 9% of the recorded minutes but 40% of the
  cost, because it cannot be planned around."*

## 2:00 — Follow one machine (Assets → CNC-01)

* Condition tab: **vibration 0.72σ, bearing temp, spindle load** — each against *this
  machine's own learned normal*, with the dashed median line drawn.
* Say the key line: **"We never compare a grinder to a compressor. Every feature is a
  deviation from that machine's own median, measured in units of its own robust spread."**
* Performance tab: OEE decomposition vs the previous window, plus the shift ledger with the
  supervisor's own notes.

## 4:00 — The honest part (Risk & evidence)

* Show the evidence timeline and the raw model output, **including the threshold and the
  consecutive-sample count**.
* Repair-now card: *"Expected cost of running to failure: ₹X. Planned window: ₹Y. Saving
  ₹Z. Here are the six inputs, and here is the caveat: this is an expected value, not a
  promise."*
* **Then open CMM-01 or any asset with thin history** and show the amber note:
  *"No risk estimate is shown, on purpose."* This is the slide that wins the review.

## 6:00 — Turn analysis into action (Alerts)

* Alert card: badge, evidence, `Acknowledge`, `Close with reason`.
* Try closing with an empty reason → **HTTP 422**. Say: *"The API refuses. A reason is the
  audit record and the feedback signal."*
* Automation & feedback tab: the five policy rules with the reason for each; the backtest
  (25 reconstructed alerts vs recorded faults, labelled **backtest**); and the live hit
  rate with its sample size.
* Say: *"This is what most dashboards never build — the twin measures whether it was right."*

## 7:30 — The decision (Scenario lab)

* Asset CNC-01, order 200 pieces, planned stop 45 min at minute 180. Run.
* Read the two cards: median, **P10 and P90**, probability of breakdown, probability of
  missing the order.
* Then switch the decision to **"Override — keep running to hit the order"** and run again.
  The breakdown probability rises. Say: **"The twin does not block the manager. It prices
  the decision."**
* Scroll to **Assumptions this run used**. Say: *"If you cannot defend these, do not quote
  the number."*

## 9:00 — Prove the data story (Data room)

* Drag in the messy file used in the tests (or any real Excel from a friendly factory).
* Read the verdict, then the flagged rows: line 5 unparseable date, line 4 unknown asset,
  duplicate row, downtime exceeding planned time.
* Point at the capability matrix: **report ✓, dashboard ✗, calibrate ✗, retrain ✗.**
* Say: *"Nothing was silently dropped. And the system will not let a dirty file change what
  it believes is normal."*
* Show the note parser on: *"CNC-03 stopped at 2pm, spindle making noise, around 45 min
  down"* → extracted fields + matched words + **needs confirmation**.

## 10:00 — Close on Trust & audit

* Provenance, the record window, the five self-checks.
* The measured table, *including* precision 0.371 and the sentence explaining why two in
  three alerts are false positives.
* Known limitations, read aloud. Every one of them.
* Final line: **"Retrain is a button. Press it and the same metrics come back, because the
  seed and the split are fixed."**

---

## Questions you will be asked, and the answers

**"Is this real data?"**
No — and the system says so in the top bar of every screen, in the database, and on the
Trust page. It is a documented causal simulator with a fixed seed, so the results are
reproducible and the ground truth is known — which is what lets us measure detection lead
time and false-alert burden, two things a real plant usually cannot measure. The Data Room
importer exists to replace it in a pilot.

**"Why is precision only 37%?"**
Because we tuned for recall. An inspection costs ~30 minutes of a fitter; an unplanned stop
on CNC-01 costs ₹18,500/hour plus scrap. The alert policy cuts volume from 7.3 to 1.85 per
asset-week, and both numbers are printed.

**"What if the machine has a channel another machine doesn't?"**
Features are deviations, not raw readings, and a missing channel is absent rather than
zero-filled. Zero-filling was a real bug we hit — it let the model learn which machine it
was looking at instead of how the machine was behaving, and it scored a machine with 7.5σ
of visible drift as healthy. `docs/METHOD.md §3` records the fix.

**"How do you know the alert was right?"**
Two ways, both shown. A **backtest** replays the last 30 days of recorded faults against
the policy — 25 reconstructed alerts, labelled as reconstructed. The **live loop** counts
closed alerts where a real fault followed, and prints the sample size next to the rate.

**"Can this run on a real factory next week?"**
The Data Room, the audit trail and the policy loop can. The *model* must be recalibrated on
that factory's register first — which is exactly what the gate reports ("calibrate model:
needs 200+ rows at 95% clean"). That honesty is the product.

**"What would you do with more time?"**
Prospective validation: freeze the model, run the policy live for 60 days, score the feedback
loop. Everything needed for that — the policy, the gate, the audit trail — is already built
and already measuring.

---

## Failure drills (do these once, so they are not surprises)

| Do this | Expected |
|---|---|
| Stop the backend, reload the app | Amber error box: "Could not load this view" + how to start the API |
| Upload a `.txt` with prose | `rejected`, with a schema explanation listing detected columns |
| Upload 3 rows of clean shifts | `accepted` but `can_train_new_model: false` with the reason |
| Close an alert with a blank reason | HTTP 422 in the UI, not a silent success |
| Ask for an asset that does not exist (`/assets/XYZ`) | 404 with a readable message |
