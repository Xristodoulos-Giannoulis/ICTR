#!/usr/bin/env python3
"""Load the Synthea CSV export into the canonical ICTR schema.

The loader:
  1. drops and recreates the ``ictr`` schema from ``etl/schema.sql``;
  2. stages every source CSV as text, keeping ``source_row`` provenance;
  3. transforms staging tables into the canonical tables;
  4. records a SHA-256 manifest of the raw files;
  5. optionally exports the canonical tables to Parquet.

The target is DuckDB by default (``ictr_local.duckdb``). A PostgreSQL load is a
separate step, because it requires database credentials.

Usage:
    .venv/Scripts/python etl/load.py
    .venv/Scripts/python etl/load.py --parquet-dir data/parquet
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import uuid
from pathlib import Path

import duckdb

SOURCE_FILES = {
    "patients": "patients.csv",
    "encounters": "encounters.csv",
    "conditions": "conditions.csv",
    "medications": "medications.csv",
    "observations": "observations.csv",
    "procedures": "procedures.csv",
    "immunizations": "immunizations.csv",
    "devices": "devices.csv",
    "supplies": "supplies.csv",
    "allergies": "allergies.csv",
    "careplans": "careplans.csv",
    "imaging_studies": "imaging_studies.csv",
    "claims": "claims.csv",
    "claims_transactions": "claims_transactions.csv",
}

EXPORT_TABLES = [
    "patient",
    "encounter",
    "clinical_item",
    "claim",
    "claim_line",
    "concept",
    "etl_manifest",
]

# Parent tables first, so foreign keys are satisfied during the COPY.
POSTGRES_TABLES = [
    "patient",
    "encounter",
    "claim",
    "claim_line",
    "clinical_item",
    "concept",
    "etl_manifest",
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def ts(col: str, nullable: bool = False) -> str:
    """SQL expression: parse a Synthea timestamp string as UTC.

    Handles both full date-times (with ``T``) and date-only values. Date-only
    values are anchored at 00:00 UTC and flagged by ``timestamp_precision``.
    """
    if nullable:
        return (
            f"CASE WHEN NULLIF({col}, '') IS NULL THEN NULL "
            f"WHEN {col} LIKE '%T%' THEN {col}::TIMESTAMPTZ "
            f"ELSE ({col} || 'T00:00:00Z')::TIMESTAMPTZ END"
        )
    return (
        f"CASE WHEN {col} LIKE '%T%' THEN {col}::TIMESTAMPTZ "
        f"ELSE ({col} || 'T00:00:00Z')::TIMESTAMPTZ END"
    )


def precision(col: str) -> str:
    return f"CASE WHEN {col} LIKE '%T%' THEN 'datetime' ELSE 'date' END"


# ---------------------------------------------------------------------------
# Loader steps
# ---------------------------------------------------------------------------
def init_schema(con: duckdb.DuckDBPyConnection, schema_path: Path) -> None:
    con.execute("DROP SCHEMA IF EXISTS ictr CASCADE")
    con.execute(schema_path.read_text(encoding="utf-8"))


def stage_csv(con: duckdb.DuckDBPyConnection, name: str, path: Path) -> None:
    """Load one CSV as text into a temp table, with a 1-based record number."""
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE stg_{name} AS
        SELECT row_number() OVER () AS source_row, *
        FROM read_csv(
            {sql_quote(str(path))},
            header = true,
            all_varchar = true,
            sample_size = -1,
            parallel = false
        )
        """
    )


# ---------------------------------------------------------------------------
# Canonical transforms
# ---------------------------------------------------------------------------
PATIENT_SQL = """
INSERT INTO ictr.patient (
    patient_id, birthdate, deathdate, gender, race, ethnicity, marital_status,
    birthplace, address, city, state, county, fips, zip, lat, lon,
    healthcare_expenses, healthcare_coverage, income, source_file, source_row
)
SELECT
    Id::UUID,
    NULLIF(BIRTHDATE, '')::DATE,
    NULLIF(DEATHDATE, '')::DATE,
    NULLIF(GENDER, ''),
    NULLIF(RACE, ''),
    NULLIF(ETHNICITY, ''),
    NULLIF(MARITAL, ''),
    NULLIF(BIRTHPLACE, ''),
    NULLIF(ADDRESS, ''),
    NULLIF(CITY, ''),
    NULLIF(STATE, ''),
    NULLIF(COUNTY, ''),
    NULLIF(FIPS, ''),
    NULLIF(ZIP, ''),
    NULLIF(LAT, '')::DOUBLE,
    NULLIF(LON, '')::DOUBLE,
    NULLIF(HEALTHCARE_EXPENSES, '')::DECIMAL(14, 2),
    NULLIF(HEALTHCARE_COVERAGE, '')::DECIMAL(14, 2),
    NULLIF(INCOME, '')::DECIMAL(14, 2),
    'patients.csv',
    source_row
FROM stg_patients
"""

ENCOUNTER_SQL = """
INSERT INTO ictr.encounter (
    encounter_id, patient_id, start_ts, stop_ts, encounter_class, code,
    description, reason_code, reason_description, organization_id, provider_id,
    payer_id, base_encounter_cost, total_claim_cost, payer_coverage,
    source_file, source_row
)
SELECT
    Id::UUID,
    PATIENT::UUID,
    {start}::TIMESTAMPTZ,
    {stop},
    ENCOUNTERCLASS,
    CODE,
    DESCRIPTION,
    NULLIF(REASONCODE, ''),
    NULLIF(REASONDESCRIPTION, ''),
    NULLIF(ORGANIZATION, '')::UUID,
    NULLIF(PROVIDER, '')::UUID,
    NULLIF(PAYER, '')::UUID,
    NULLIF(BASE_ENCOUNTER_COST, '')::DECIMAL(14, 2),
    NULLIF(TOTAL_CLAIM_COST, '')::DECIMAL(14, 2),
    NULLIF(PAYER_COVERAGE, '')::DECIMAL(14, 2),
    'encounters.csv',
    source_row
FROM stg_encounters
""".format(start=ts('"START"'), stop=ts('"STOP"', nullable=True))


CLINICAL_COLUMNS = """
    item_id, patient_id, encounter_id, item_type, source_table, source_row,
    source_vocabulary, source_code, description, start_ts, stop_ts,
    timestamp_precision, category, value, units, value_type, reason_code,
    reason_description, details
"""

CLINICAL_SELECTS = [
    # conditions
    f"""
    SELECT
        'conditions:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'condition', 'conditions.csv', source_row,
        COALESCE(NULLIF("SYSTEM", ''), 'SNOMED-CT'), CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        NULL::JSON
    FROM stg_conditions
    """,
    # medications
    f"""
    SELECT
        'medications:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'medication', 'medications.csv', source_row,
        'RxNorm', CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        NULLIF(REASONCODE, ''), NULLIF(REASONDESCRIPTION, ''),
        json_object(
            'payer', PAYER,
            'base_cost', BASE_COST,
            'payer_coverage', PAYER_COVERAGE,
            'dispenses', DISPENSES,
            'total_cost', TOTALCOST
        )
    FROM stg_medications
    """,
    # observations
    f"""
    SELECT
        'observations:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'observation', 'observations.csv', source_row,
        'LOINC', CODE, DESCRIPTION,
        {ts('"DATE"')}, NULL::TIMESTAMPTZ, {precision('"DATE"')},
        NULLIF(CATEGORY, ''), "VALUE", NULLIF("UNITS", ''), NULLIF("TYPE", ''),
        NULL::TEXT, NULL::TEXT, NULL::JSON
    FROM stg_observations
    """,
    # procedures
    f"""
    SELECT
        'procedures:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'procedure', 'procedures.csv', source_row,
        COALESCE(NULLIF("SYSTEM", ''), 'SNOMED-CT'), CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        NULLIF(REASONCODE, ''), NULLIF(REASONDESCRIPTION, ''),
        json_object('base_cost', BASE_COST)
    FROM stg_procedures
    """,
    # immunizations
    f"""
    SELECT
        'immunizations:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'immunization', 'immunizations.csv', source_row,
        'CVX', CODE, DESCRIPTION,
        {ts('"DATE"')}, NULL::TIMESTAMPTZ, {precision('"DATE"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        json_object('cost', BASE_COST)
    FROM stg_immunizations
    """,
    # devices
    f"""
    SELECT
        'devices:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'device', 'devices.csv', source_row,
        'SNOMED-CT', CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        json_object('udi', UDI)
    FROM stg_devices
    """,
    # supplies
    f"""
    SELECT
        'supplies:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'supply', 'supplies.csv', source_row,
        'SNOMED-CT', CODE, DESCRIPTION,
        {ts('"DATE"')}, NULL::TIMESTAMPTZ, {precision('"DATE"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        json_object('quantity', QUANTITY)
    FROM stg_supplies
    """,
    # allergies
    f"""
    SELECT
        'allergies:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'allergy', 'allergies.csv', source_row,
        COALESCE(NULLIF("SYSTEM", ''), 'SNOMED-CT'), CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULLIF(CATEGORY, ''), NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        json_object(
            'type', "TYPE",
            'reaction1', REACTION1,
            'description1', DESCRIPTION1,
            'severity1', SEVERITY1,
            'reaction2', REACTION2,
            'description2', DESCRIPTION2,
            'severity2', SEVERITY2
        )
    FROM stg_allergies
    """,
    # care plans
    f"""
    SELECT
        'careplans:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'care_plan', 'careplans.csv', source_row,
        'SNOMED-CT', CODE, DESCRIPTION,
        {ts('"START"')}, {ts('"STOP"', nullable=True)}, {precision('"START"')},
        NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        NULLIF(REASONCODE, ''), NULLIF(REASONDESCRIPTION, ''),
        NULL::JSON
    FROM stg_careplans
    """,
    # imaging studies
    f"""
    SELECT
        'imaging_studies:' || source_row::TEXT, PATIENT::UUID,
        NULLIF(ENCOUNTER, '')::UUID, 'imaging_study', 'imaging_studies.csv', source_row,
        'SNOMED-CT', PROCEDURE_CODE,
        COALESCE(MODALITY_DESCRIPTION, '') ||
            CASE WHEN BODYSITE_DESCRIPTION IS NULL THEN ''
                 ELSE ' - ' || BODYSITE_DESCRIPTION END,
        {ts('"DATE"')}, NULL::TIMESTAMPTZ, {precision('"DATE"')},
        MODALITY_DESCRIPTION, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT, NULL::TEXT,
        json_object(
            'series_uid', SERIES_UID,
            'body_site_code', BODYSITE_CODE,
            'body_site', BODYSITE_DESCRIPTION,
            'modality_code', MODALITY_CODE,
            'modality', MODALITY_DESCRIPTION,
            'instance_uid', INSTANCE_UID,
            'sop_code', SOP_CODE,
            'sop_description', SOP_DESCRIPTION
        )
    FROM stg_imaging_studies
    """,
]

CLINICAL_SQL = (
    f"INSERT INTO ictr.clinical_item ({CLINICAL_COLUMNS})\n"
    + "\nUNION ALL\n".join(CLINICAL_SELECTS)
)

CLAIM_SQL = f"""
INSERT INTO ictr.claim (
    claim_id, patient_id, encounter_id, provider_id, supervising_provider_id,
    referring_provider_id, primary_insurance_id, secondary_insurance_id,
    department_id, patient_department_id, appointment_id, current_illness_ts,
    service_ts, status1, status2, statusp, outstanding1, outstanding2,
    outstandingp, diagnosis_codes, details, source_file, source_row
)
SELECT
    Id::UUID,
    PATIENTID::UUID,
    NULLIF(APPOINTMENTID, '')::UUID,
    NULLIF(PROVIDERID, '')::UUID,
    NULLIF(SUPERVISINGPROVIDERID, '')::UUID,
    NULLIF(REFERRINGPROVIDERID, '')::UUID,
    NULLIF(PRIMARYPATIENTINSURANCEID, '')::UUID,
    NULLIF(SECONDARYPATIENTINSURANCEID, '')::UUID,
    NULLIF(DEPARTMENTID, ''),
    NULLIF(PATIENTDEPARTMENTID, ''),
    NULLIF(APPOINTMENTID, '')::UUID,
    {ts('CURRENTILLNESSDATE', nullable=True)},
    {ts('SERVICEDATE', nullable=True)},
    STATUS1, STATUS2, STATUSP,
    NULLIF(OUTSTANDING1, '')::DECIMAL(14, 2),
    NULLIF(OUTSTANDING2, '')::DECIMAL(14, 2),
    NULLIF(OUTSTANDINGP, '')::DECIMAL(14, 2),
    to_json([DIAGNOSIS1, DIAGNOSIS2, DIAGNOSIS3, DIAGNOSIS4,
             DIAGNOSIS5, DIAGNOSIS6, DIAGNOSIS7, DIAGNOSIS8]),
    json_object(
        'last_billed_1', LASTBILLEDDATE1,
        'last_billed_2', LASTBILLEDDATE2,
        'last_billed_p', LASTBILLEDDATEP,
        'claim_type_1', HEALTHCARECLAIMTYPEID1,
        'claim_type_2', HEALTHCARECLAIMTYPEID2
    ),
    'claims.csv',
    source_row
FROM stg_claims
"""

CLAIM_LINE_SQL = f"""
INSERT INTO ictr.claim_line (
    claim_line_id, claim_id, patient_id, line_type, amount, method, from_ts,
    to_ts, place_of_service, procedure_code, units, unit_amount, payments,
    adjustments, transfers, outstanding, details, source_file, source_row
)
SELECT
    Id::UUID,
    CLAIMID::UUID,
    PATIENTID::UUID,
    "TYPE",
    NULLIF(AMOUNT, '')::DECIMAL(14, 2),
    METHOD,
    {ts('FROMDATE', nullable=True)},
    {ts('TODATE', nullable=True)},
    NULLIF(PLACEOFSERVICE, '')::UUID,
    PROCEDURECODE,
    NULLIF(UNITS, '')::DECIMAL(14, 2),
    NULLIF(UNITAMOUNT, '')::DECIMAL(14, 2),
    NULLIF(PAYMENTS, '')::DECIMAL(14, 2),
    NULLIF(ADJUSTMENTS, '')::DECIMAL(14, 2),
    NULLIF(TRANSFERS, '')::DECIMAL(14, 2),
    NULLIF(OUTSTANDING, '')::DECIMAL(14, 2),
    json_object(
        'charge_id', CHARGEID,
        'modifier1', MODIFIER1,
        'modifier2', MODIFIER2,
        'diagnosis_ref1', DIAGNOSISREF1,
        'diagnosis_ref2', DIAGNOSISREF2,
        'diagnosis_ref3', DIAGNOSISREF3,
        'diagnosis_ref4', DIAGNOSISREF4,
        'notes', NOTES,
        'transfer_out_id', TRANSFEROUTID,
        'transfer_type', TRANSFERTYPE,
        'appointment_id', APPOINTMENTID
    ),
    'claims_transactions.csv',
    source_row
FROM stg_claims_transactions
"""

TRANSFORMS = [
    ("patient", PATIENT_SQL),
    ("encounter", ENCOUNTER_SQL),
    ("clinical_item", CLINICAL_SQL),
    ("claim", CLAIM_SQL),
    ("claim_line", CLAIM_LINE_SQL),
]


# ---------------------------------------------------------------------------
# Manifest and export
# ---------------------------------------------------------------------------
def insert_manifest(con: duckdb.DuckDBPyConnection, source_dir: Path) -> str:
    run_id = str(uuid.uuid4())
    for name, filename in SOURCE_FILES.items():
        path = source_dir / filename
        row_count = con.execute(f"SELECT count(*) FROM stg_{name}").fetchone()[0]
        con.execute(
            "INSERT INTO ictr.etl_manifest "
            "(run_id, source_file, sha256, row_count) "
            f"VALUES ('{run_id}'::UUID, ?, ?, ?)",
            [filename, sha256_file(path), row_count],
        )
    return run_id


def export_parquet(con: duckdb.DuckDBPyConnection, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for table in EXPORT_TABLES:
        target = out_dir / f"{table}.parquet"
        con.execute(
            f"COPY ictr.{table} TO {sql_quote(str(target))} (FORMAT PARQUET)"
        )


def push_postgres(
    con: duckdb.DuckDBPyConnection, schema_path: Path, dsn: str
) -> None:
    """Copy the canonical tables from DuckDB into PostgreSQL.

    The password is never passed here: libpq reads it from pgpass / the
    environment. The target schema is recreated from etl/schema.sql.
    """
    import csv
    import io

    import psycopg

    batch_size = 10_000

    with psycopg.connect(dsn) as pg:
        with pg.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS ictr CASCADE")
            cur.execute(schema_path.read_text(encoding="utf-8"))

            for table in POSTGRES_TABLES:
                duck_cur = con.execute(f"SELECT * FROM ictr.{table}")
                columns = [desc[0] for desc in duck_cur.description]
                column_list = ", ".join(columns)
                copy_sql = (
                    f"COPY ictr.{table} ({column_list}) "
                    "FROM STDIN WITH (FORMAT CSV, NULL '\\N')"
                )
                with cur.copy(copy_sql) as copy:
                    buffer = io.StringIO()
                    writer = csv.writer(buffer, lineterminator="\n")
                    while True:
                        rows = duck_cur.fetchmany(batch_size)
                        if not rows:
                            break
                        writer.writerows(
                            [r"\N" if value is None else value for value in row]
                            for row in rows
                        )
                        copy.write(buffer.getvalue())
                        buffer.seek(0)
                        buffer.truncate(0)
        pg.commit()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="synthea", help="Synthea CSV directory")
    parser.add_argument("--duckdb", default="ictr_local.duckdb", help="DuckDB database file")
    parser.add_argument("--schema", default="etl/schema.sql", help="DDL file")
    parser.add_argument(
        "--parquet-dir", default=None, help="optional Parquet export directory"
    )
    parser.add_argument(
        "--postgres-dsn",
        default=None,
        help="optional libpq DSN; when set, also copy the tables into PostgreSQL",
    )
    args = parser.parse_args(argv)

    source_dir = Path(args.source)
    missing = [
        filename
        for filename in SOURCE_FILES.values()
        if not (source_dir / filename).exists()
    ]
    if missing:
        print(f"Missing source files in {source_dir}: {', '.join(missing)}", file=sys.stderr)
        return 2

    con = duckdb.connect(args.duckdb)
    try:
        init_schema(con, Path(args.schema))

        for name, filename in SOURCE_FILES.items():
            stage_csv(con, name, source_dir / filename)

        for label, sql in TRANSFORMS:
            con.execute(sql)
            count = con.execute(
                f"SELECT count(*) FROM ictr.{label}"
            ).fetchone()[0]
            print(f"loaded {label}: {count} rows")

        run_id = insert_manifest(con, source_dir)
        print(f"manifest run: {run_id}")

        if args.parquet_dir:
            export_parquet(con, Path(args.parquet_dir))
            print(f"exported Parquet to {args.parquet_dir}")

        if args.postgres_dsn:
            push_postgres(con, Path(args.schema), args.postgres_dsn)
            print("loaded canonical tables into PostgreSQL")
    finally:
        con.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
