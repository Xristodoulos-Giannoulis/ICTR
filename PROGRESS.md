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

Note: the dataset is the published 100-patient Synthea sample; we have not
recounted the patient rows independently.
