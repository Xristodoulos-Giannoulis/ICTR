# Data quality report

- Generated: 2026-12-23 11:44:29Z
- Database: `ictr_local.duckdb`
- Checks: 42 (PASS 16, FAIL 2, INFO 24)

## Failures

- **claim lines to < from** (temporal): 22 rows
- **items stop < start** (temporal): 5 rows

## All checks

### domain

| Check | Status | Value | Details |
|---|---|---|---|
| invalid timestamp precision | PASS | 0 rows |  |
| encounter class distribution | INFO |  | ambulatory=3691, emergency=278, hospice=18, inpatient=116, outpatient=841, snf=19, urgentcare=377, virtual=21, wellness=1525 |
| item type distribution | INFO |  | allergy=139, care_plan=387, condition=4453, device=744, imaging_study=12227, immunization=1753, medication=4686, observation=94255, procedure=18878, supply=3590 |

### integrity

| Check | Status | Value | Details |
|---|---|---|---|
| claim patient != encounter patient | PASS | 0 rows |  |
| item patient != encounter patient | PASS | 0 rows |  |
| orphan claim lines (claim) | PASS | 0 rows |  |
| orphan claims (encounter) | PASS | 0 rows |  |
| orphan claims (patient) | PASS | 0 rows |  |
| orphan clinical items (encounter) | PASS | 0 rows |  |
| orphan clinical items (patient) | PASS | 0 rows |  |
| orphan encounters (patient) | PASS | 0 rows |  |

### temporal

| Check | Status | Value | Details |
|---|---|---|---|
| claim lines to < from | FAIL | 22 rows |  |
| encounters stop < start | PASS | 0 rows |  |
| items stop < start | FAIL | 5 rows |  |
| encounters with open stop | INFO | 0 rows |  |
| items starting after encounter stop | INFO | 8546 rows |  |
| items starting before encounter | INFO | 8310 rows |  |

### uniqueness

| Check | Status | Value | Details |
|---|---|---|---|
| duplicate claim ids | PASS | 0 groups |  |
| duplicate claim line ids | PASS | 0 groups |  |
| duplicate clinical item ids | PASS | 0 groups |  |
| duplicate encounter ids | PASS | 0 groups |  |
| duplicate patient ids | PASS | 0 groups |  |
| duplicate source rows | PASS | 0 groups |  |

### completeness

| Check | Status | Value | Details |
|---|---|---|---|
| clinical item date-only | INFO | 8569 rows |  |
| clinical item missing encounter | INFO | 2.3 % |  |
| clinical item open stop | INFO | 80.66 % |  |
| encounter reason coverage | INFO | 61.57 % |  |
| observation missing value | INFO | 0 % |  |

### distribution

| Check | Status | Value | Details |
|---|---|---|---|
| encounters with no reason and no condition | INFO | 10.47 % |  |
| max conditions per encounter | INFO | 7 conditions |  |
| mean conditions per encounter with conditions | INFO | 1.54 conditions |  |
| reason coverage by encounter class | INFO |  | ambulatory: 3562/3691; emergency: 195/278; hospice: 13/18; inpatient: 116/116; outpatient: 297/841; snf: 19/19; urgentcare: 0/377; virtual: 21/21; wellness: 17/1525 |

### manifest

| Check | Status | Value | Details |
|---|---|---|---|
| latest loader run | INFO | 14 files | allergies.csv (139 rows), careplans.csv (387 rows), claims.csv (11572 rows), claims_transactions.csv (133264 rows), conditions.csv (4453 rows), devices.csv (744 rows), encounters.csv (6886 rows), imaging_studies.csv (12227 rows), immunizations.csv (1753 rows), medications.csv (4686 rows), observations.csv (94255 rows), patients.csv (118 rows), procedures.csv (18878 rows), supplies.csv (3590 rows) |

### volume

| Check | Status | Value | Details |
|---|---|---|---|
| claim lines | INFO | 133264 rows |  |
| claims | INFO | 11572 rows |  |
| clinical items | INFO | 141112 rows |  |
| conditions | INFO | 4453 rows |  |
| encounters | INFO | 6886 rows |  |
| medications | INFO | 4686 rows |  |
| observations | INFO | 94255 rows |  |
| patients | INFO | 118 rows |  |
| procedures | INFO | 18878 rows |  |
