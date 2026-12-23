# ICTR Thesis - Implementation Progress

Project: Interactive Contextual Top-k Relevance (ICTR) for patient records.
Context model: c = (Service, normalized primary problem).
Repo: https://github.com/Xristodoulos-Giannoulis/ICTR

Implementation pipeline:
1. Dataset
2. ETL
3. Normalize
4. Records (items + phi(t,c))
5. Labels (fit u*)
6. Simulation (oracle / query / update)

---

## Step 1 - Dataset

Status: DONE for Synthea (CSV). MIMIC-IV deferred.

Source:
- Synthea project downloads page (synthea.mitre.org), listing:
  "Latest Version of Synthea"
  "100 Sample Synthetic Patient Records, C-CDA : 7 MB"
  "100 Sample Synthetic Patient Records, CSV : 7 MB"
- We downloaded the CSV distribution (about 7 MB). The C-CDA version was not downloaded.

Local location:
- synthea/ (kept out of the GitHub repo via .gitignore; stays on disk only)

Files present (18 CSVs):
- patients.csv, encounters.csv
- conditions.csv, medications.csv, observations.csv, procedures.csv
- careplans.csv, immunizations.csv, devices.csv, supplies.csv
- allergies.csv, imaging_studies.csv
- claims.csv, claims_transactions.csv, payer_transitions.csv, payers.csv
- organizations.csv, providers.csv

What was verified by manual inspection:
- Patients and encounters are linked by the PATIENT UUID; clinical items
  (conditions, medications, observations, procedures, care plans) also carry
  the ENCOUNTER UUID. Claims link patient and encounter, and claims_transactions
  join through the claim ID.
- Encounters have REASONCODE / REASONDESCRIPTION columns, but they are often
  empty (e.g. routine wellness visits). When present, the reason can be a
  diagnosis or a procedure/screening, and it does not always match a recorded
  condition (e.g. an appendicitis encounter with only "History of appendectomy").
- Timestamp precision is mixed: encounters, medications, observations and
  procedures use full date-time; conditions and care plans use dates only.
  Observation timestamps equal the encounter START in the samples inspected.
- Conditions can have empty STOP dates and can stay active across later
  encounters, so "items at this visit" needs interval logic (START <= t and
  STOP empty or >= t), not just the ENCOUNTER foreign key.
- patients.csv is current-state (e.g. DEATHDATE), which can leak future
  information when reconstructing an earlier encounter.

Note: patients.csv actually contains 118 patients and 6,886 encounters; the
download is labelled as a 100-patient sample.

## Context definitions (Step 2 input)

### Primary problem (b) - solid
Priority rule:
1. REASONCODE when present.
2. Else a condition at the encounter (disorder > finding > situation, then
   same-day START, latest START, file order).
3. Else the encounter CODE/DESCRIPTION.

Every context carries flags: problem_source (reason/condition/encounter),
problem_kind (disorder/finding/procedure/regime-therapy/situation),
confidence (high/medium/low), ambiguous, reason_is_clinical.

Evidence: 4,240 / 6,886 encounters have a reason; 1,925 more have conditions;
721 fall back to the encounter code. Rejected alternatives: Service derived
from the problem domain (couples s to b), the latest active chronic condition
as b, and always using the encounter code.

### Service (s) - a proxy, less solid
Service := ENCOUNTERCLASS (ambulatory, wellness, outpatient, urgentcare,
emergency, inpatient, virtual, snf, hospice), with a parent grouping for
sharing: ambulatory = {ambulatory, wellness, outpatient}; acute unscheduled =
{emergency, urgentcare}; hospital/post-acute = {inpatient, snf, hospice};
telehealth = {virtual}.

This does not fully correspond to the original plan, where s was a clinician
specialty: all 283 Synthea providers have SPECIALITY = GENERAL PRACTICE, so
Synthea offers no specialty variation. Treat Service as a care-setting proxy
and record the limitation.

## Step 2 - ETL

Status: loader and quality report working; the canonical tables are loaded
into DuckDB and into PostgreSQL (`ictr` database, 150 MB, counts verified,
0 orphan clinical items).

Artifacts:
- etl/schema.sql - canonical DDL (7 tables)
- etl/load.py - Synthea CSV -> canonical tables, manifest, optional Parquet
- etl/quality_checks.sql - 42 checks
- etl/quality_report.py - writes reports/data_quality.md and .json

First run on Synthea:
- 118 patients, 6,886 encounters
- 141,112 clinical items: 94,255 observations, 18,878 procedures,
  12,227 imaging studies, 4,686 medications, 4,453 conditions, 3,590 supplies,
  1,753 immunizations, 744 devices, 387 care plans, 139 allergies
- 11,572 claims, 133,264 claim lines
- Quality report: 42 checks, 16 PASS, 2 FAIL, 24 INFO

Known raw-data anomalies (loaded as-is, not corrected):
- 5 medication rows with STOP before START
- 22 claim lines with TODATE before FROMDATE

Observations relevant to reconstruction:
- 3,249 observations have no encounter.
- 8,310 items start before their encounter; 8,546 start after its STOP.
  encounter.stop_ts is therefore not a reliable event cutoff.
- 8,569 items are date-only; 80.66% of items have an open STOP.
