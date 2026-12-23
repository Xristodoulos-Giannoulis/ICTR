# Canonical ETL Schema

Status: Step 2 (ETL) contract. Implementation: `etl/schema.sql`.
Dataset: local `synthea/` folder (118 patients, 6,886 encounters; gitignored).
Primary target: PostgreSQL. DuckDB is the local analytics / Parquet engine.
Scope: raw CSVs -> staging -> canonical tables -> data-quality report. No
clinical normalization here; that is Step 3.

## 1. Purpose

The ETL layer turns the Synthea CSV export into a small, typed, queryable set
of canonical tables with stable keys, parsed timestamps and lineage back to the
source file and record. It must be reproducible: the same raw files plus the
same loader version produce the same database.

Raw data is immutable. The loader reads `synthea/` and writes only to the
database (and derived Parquet files). It never edits the CSVs.

## 2. Layers and artifacts

| Layer | Artifact | In git? |
|---|---|---|
| Raw | `synthea/*.csv` | no (gitignored) |
| Staging | one table per CSV, all columns as text + provenance | no |
| Canonical | `ictr.patient`, `ictr.encounter`, `ictr.clinical_item`, `ictr.claim`, `ictr.claim_line`, `ictr.concept` | DDL yes, data no |
| Metadata | `ictr.etl_manifest` (file hashes, row counts, run id) | DDL yes, data no |
| Quality | `reports/data_quality.md` + `.json` | yes |
| Analytics | Parquet exports of the canonical tables | no |

## 3. Conventions

- **Timestamps are UTC.** All Synthea date-times end in `Z`.
- **Date-only sources are not given a fake time.** Conditions and care plans
  have dates only. They are stored in `start_ts`/`stop_ts` at 00:00 UTC with
  `timestamp_precision = 'date'`, and must be treated as whole-day intervals
  by downstream code. Rows with a real time get `'datetime'`.
- **Open intervals.** An empty STOP becomes `NULL`, meaning "still open".
- **Empty strings become `NULL`** for every nullable column.
- **Provenance.** Every canonical row carries `source_file` and `source_row`.
  `source_row` is the 1-based data record number in the parsed CSV (header
  excluded), so it is stable under re-parsing.
- **Deterministic item IDs.** `clinical_item.item_id = source_table || ':' ||
  source_row` (e.g. `conditions:42`). Reruns cannot create new IDs.
- **No direct identifiers.** SSN, driver's licence, passport and names are
  deliberately not loaded, even though Synthea is synthetic.
- **JSON, not JSONB.** The DDL uses `JSON` so the same script runs on
  PostgreSQL and DuckDB. PostgreSQL can cast to `jsonb` later.
- **Vocabulary column is required.** Where Synthea omits a code system, the
  loader records the inferred vocabulary (RxNorm for medications, LOINC for
  observations, CVX for immunizations, SNOMED-CT otherwise).

## 4. Core tables

### 4.1 `ictr.patient`

Grain: one row per patient. Primary key: `patient_id`.
Source: `patients.csv`. This is **current-state** demographics, not the
patient's state at a chosen encounter.

| Column | Type | Notes |
|---|---|---|
| `patient_id` | UUID | Synthea `Id` |
| `birthdate`, `deathdate` | DATE | `deathdate` is a future fact for earlier encounters |
| `gender`, `race`, `ethnicity`, `marital_status` | TEXT | |
| `birthplace`, `address`, `city`, `state`, `county`, `fips`, `zip` | TEXT | current address |
| `lat`, `lon` | DOUBLE PRECISION | range-checked |
| `healthcare_expenses`, `healthcare_coverage`, `income` | NUMERIC(14,2) | |
| `source_file`, `source_row` | TEXT, BIGINT | provenance |

Excluded: `SSN`, `DRIVERS`, `PASSPORT`, `PREFIX`, `FIRST`, `MIDDLE`, `LAST`,
`SUFFIX`, `MAIDEN`.

### 4.2 `ictr.encounter`

Grain: one row per encounter. Primary key: `encounter_id`.
Foreign key: `patient_id -> patient`. Source: `encounters.csv`.

| Column | Type | Notes |
|---|---|---|
| `encounter_id` | UUID | |
| `patient_id` | UUID | NOT NULL |
| `start_ts`, `stop_ts` | TIMESTAMPTZ | `stop_ts` may be NULL; `stop_ts >= start_ts` |
| `encounter_class` | TEXT | **the Service proxy** (see section 6) |
| `code`, `description` | TEXT | encounter type (often a procedure/environment) |
| `reason_code`, `reason_description` | TEXT | may be NULL |
| `organization_id`, `provider_id`, `payer_id` | UUID | opaque for now; dimensions deferred |
| `base_encounter_cost`, `total_claim_cost`, `payer_coverage` | NUMERIC(14,2) | |
| `source_file`, `source_row` | TEXT, BIGINT | |

Known `encounter_class` values: `ambulatory`, `wellness`, `outpatient`,
`urgentcare`, `emergency`, `inpatient`, `virtual`, `snf`, `hospice`.

### 4.3 `ictr.clinical_item`

Grain: one row per item instance from any clinical source table.
Primary key: `item_id` (deterministic). Unique: `(source_table, source_row)`.
Foreign keys: `patient_id -> patient`, `encounter_id -> encounter` (nullable
for future non-visit items).

| Column | Type | Notes |
|---|---|---|
| `item_id` | TEXT | `source_table:source_row` |
| `patient_id` | UUID | NOT NULL |
| `encounter_id` | UUID | nullable (3,249 observations have no encounter) |
| `item_type` | TEXT | condition, medication, observation, procedure, immunization, device, supply, allergy, care_plan, imaging_study |
| `source_table`, `source_row` | TEXT, BIGINT | unique together |
| `source_vocabulary`, `source_code` | TEXT | e.g. SNOMED-CT / 10509002 |
| `description` | TEXT | |
| `start_ts`, `stop_ts` | TIMESTAMPTZ | `start_ts` NOT NULL; `stop_ts` NULL = open |
| `timestamp_precision` | TEXT | `date` or `datetime` |
| `category` | TEXT | observation category, when present |
| `value`, `units`, `value_type` | TEXT | observation value / units / TYPE |
| `reason_code`, `reason_description` | TEXT | medications, procedures, care plans |
| `details` | JSON | type-specific fields (costs, dispenses, UDI, reactions, ...) |

`item_type` values and sources are listed in section 5.

### 4.4 `ictr.claim` and `ictr.claim_line`

Grain: `claim` = one claim header (`claims.csv`); `claim_line` = one
transaction line (`claims_transactions.csv`).
Primary keys: `claim_id`, `claim_line_id`.
Foreign keys: `claim.patient_id -> patient`, `claim.encounter_id -> encounter`,
`claim_line.claim_id -> claim`.

These are financial/administrative records, not clinical items. They are kept
for validation and cost context, not for relevance. Wide source columns are
promoted only when useful (`service_ts`, `status`, `outstanding`,
`diagnosis_codes`) and the rest go into `details` JSON. Claim line dates are
timestamps (`from_ts`, `to_ts`), not dates.

### 4.5 `ictr.concept`

Grain: one row per `(vocabulary, code)`. Primary key: `(vocabulary, code)`.
Populated during Step 3 (Normalize); the table exists now so the mapping has a
stable home.

| Column | Type | Notes |
|---|---|---|
| `vocabulary`, `code` | TEXT | composite key |
| `display` | TEXT | source description |
| `umls_cui` | TEXT | filled in Normalize |
| `semantic_group`, `preferred_name` | TEXT | filled in Normalize |

### 4.6 `ictr.etl_manifest`

One row per source file per loader run: `run_id`, `source_file`, `sha256`,
`row_count`, `loaded_at`. The SHA-256 pins every downstream result to an exact
dataset version.

## 5. Source to canonical mapping

| Source CSV | `item_type` | Vocabulary | Start / stop |
|---|---|---|---|
| `conditions.csv` | condition | SNOMED-CT (`SYSTEM`) | `START` / `STOP` (date-only) |
| `medications.csv` | medication | RxNorm (inferred) | `START` / `STOP` |
| `observations.csv` | observation | LOINC (inferred) | `DATE` / none |
| `procedures.csv` | procedure | SNOMED-CT (`SYSTEM`) | `START` / `STOP` |
| `immunizations.csv` | immunization | CVX (inferred) | `DATE` / none |
| `devices.csv` | device | SNOMED-CT (inferred) | `START` / `STOP` |
| `supplies.csv` | supply | SNOMED-CT (inferred) | `DATE` / none |
| `allergies.csv` | allergy | SNOMED-CT (`SYSTEM`) | `START` / `STOP` |
| `careplans.csv` | care_plan | SNOMED-CT (inferred) | `START` / `STOP` (date-only) |
| `imaging_studies.csv` | imaging_study | SNOMED-CT (`PROCEDURE_CODE`) | `DATE` / none |

`encounters.csv`, `patients.csv`, `claims.csv` and
`claims_transactions.csv` feed their own tables. `providers.csv`,
`organizations.csv`, `payers.csv` and `payer_transitions.csv` are not loaded
yet; their IDs stay as opaque attributes on encounters and claims.

## 6. Derived context (reference)

- **Service** := `encounter.encounter_class`, a care-setting proxy. It is not
  the specialty-based `s` of the original plan, because all 283 Synthea
  providers are `GENERAL PRACTICE`. Parent grouping for sharing:
  ambulatory = {ambulatory, wellness, outpatient}, acute unscheduled =
  {emergency, urgentcare}, hospital/post-acute = {inpatient, snf, hospice},
  telehealth = {virtual}.
- **Primary problem** := `REASONCODE` if present; else a condition at the
  encounter (disorder > finding > situation, same-day START, latest START,
  file order); else the encounter `CODE/DESCRIPTION`. Every context is tagged
  with `problem_source`, `problem_kind`, `confidence`, `ambiguous` and
  `reason_is_clinical`.

These are built after the ETL, not stored in these tables.

## 7. Data-quality report (required)

Every loader run generates `reports/data_quality.md` and
`reports/data_quality.json`. Checks are either **fail** (hard threshold) or
**info** (tracked number).

Hard checks (must be zero):
- orphan `encounter.patient_id`, `clinical_item.patient_id`,
  `clinical_item.encounter_id`, `claim.patient_id`, `claim.encounter_id`
- duplicate primary keys, duplicate `(source_table, source_row)`
- `stop_ts < start_ts` (encounters and items), `claim_line.to_date < from_date`
- item patient != its encounter's patient
- unparsable required values (UUID, timestamp)

Known exceptions in the current Synthea export (loaded as-is and reported as
FAIL rather than silently corrected): 5 medication rows with STOP before
START, and 22 claim lines with TODATE before FROMDATE. The corresponding
database CHECK constraints were removed for this reason; the report keeps
them visible.

Informational checks:
- row counts per source file and canonical table
- null rate per column (`REASONCODE` coverage is 61.6% overall)
- reason coverage by encounter class
- counts by `timestamp_precision`
- items whose interval falls outside their encounter window
- conditions per encounter, items per patient/visit
- top problems and encounter classes (distribution skew)
- SHA-256 manifest of every raw file

## 8. Deferred to later steps

- Concept normalization and `umls_cui` population (Step 3).
- `context` table for `(Service, primary problem)` (Step 4).
- Provider, organization and payer dimensions.
- Payer transition history (`payer_transitions.csv`).
- C-CDA source (not downloaded; only the CSV distribution is present).

## 9. How to apply

PostgreSQL (primary):

```powershell
psql -U postgres -d ictr -f etl/schema.sql
```

DuckDB (local analytics):

```powershell
duckdb ictr_local.duckdb -c ".read etl/schema.sql"
```

The loader should apply this DDL to an empty schema. `etl/schema.sql` is the
contract; `etl/load.py` and `etl/quality_checks.sql` are the next artifacts.
