-- ===========================================================================
-- etl/quality_checks.sql
-- One result set: category, check_name, severity, status, metric_value,
--                  unit, details
--
-- severity = 'fail' -> status PASS only when the metric is 0
-- severity = 'info' -> status INFO; the number is tracked, not enforced
--
-- Run with etl/quality_report.py after etl/load.py.
-- ===========================================================================

SELECT 'volume' AS category, 'patients' AS check_name, 'info' AS severity,
       'INFO' AS status, count(*)::DOUBLE AS metric_value, 'rows' AS unit,
       NULL::TEXT AS details
FROM ictr.patient
UNION ALL
SELECT 'volume', 'encounters', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.encounter
UNION ALL
SELECT 'volume', 'clinical items', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item
UNION ALL
SELECT 'volume', 'conditions', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE item_type = 'condition'
UNION ALL
SELECT 'volume', 'medications', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE item_type = 'medication'
UNION ALL
SELECT 'volume', 'observations', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE item_type = 'observation'
UNION ALL
SELECT 'volume', 'procedures', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE item_type = 'procedure'
UNION ALL
SELECT 'volume', 'claims', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim
UNION ALL
SELECT 'volume', 'claim lines', 'info', 'INFO', count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim_line

-- ---------------------------------------------------------------------------
-- Completeness
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'completeness', 'encounter reason coverage', 'info', 'INFO',
       round(100.0 * count(*) FILTER (WHERE reason_code IS NOT NULL)
             / nullif(count(*), 0), 2), '%', NULL::TEXT
FROM ictr.encounter
UNION ALL
SELECT 'completeness', 'clinical item missing encounter', 'info', 'INFO',
       round(100.0 * count(*) FILTER (WHERE encounter_id IS NULL)
             / nullif(count(*), 0), 2), '%', NULL::TEXT
FROM ictr.clinical_item
UNION ALL
SELECT 'completeness', 'clinical item open stop', 'info', 'INFO',
       round(100.0 * count(*) FILTER (WHERE stop_ts IS NULL)
             / nullif(count(*), 0), 2), '%', NULL::TEXT
FROM ictr.clinical_item
UNION ALL
SELECT 'completeness', 'clinical item date-only', 'info', 'INFO',
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE timestamp_precision = 'date'
UNION ALL
SELECT 'completeness', 'observation missing value', 'info', 'INFO',
       round(100.0 * count(*) FILTER (WHERE value IS NULL)
             / nullif(count(*), 0), 2), '%', NULL::TEXT
FROM ictr.clinical_item WHERE item_type = 'observation'

-- ---------------------------------------------------------------------------
-- Referential integrity
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'integrity', 'orphan encounters (patient)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.encounter e
WHERE NOT EXISTS (SELECT 1 FROM ictr.patient p WHERE p.patient_id = e.patient_id)
UNION ALL
SELECT 'integrity', 'orphan clinical items (patient)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item i
WHERE NOT EXISTS (SELECT 1 FROM ictr.patient p WHERE p.patient_id = i.patient_id)
UNION ALL
SELECT 'integrity', 'orphan clinical items (encounter)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item i
WHERE i.encounter_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM ictr.encounter e WHERE e.encounter_id = i.encounter_id)
UNION ALL
SELECT 'integrity', 'orphan claims (patient)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim c
WHERE NOT EXISTS (SELECT 1 FROM ictr.patient p WHERE p.patient_id = c.patient_id)
UNION ALL
SELECT 'integrity', 'orphan claims (encounter)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim c
WHERE c.encounter_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM ictr.encounter e WHERE e.encounter_id = c.encounter_id)
UNION ALL
SELECT 'integrity', 'orphan claim lines (claim)', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim_line l
WHERE NOT EXISTS (SELECT 1 FROM ictr.claim c WHERE c.claim_id = l.claim_id)
UNION ALL
SELECT 'integrity', 'item patient != encounter patient', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item i
JOIN ictr.encounter e ON e.encounter_id = i.encounter_id
WHERE i.patient_id <> e.patient_id
UNION ALL
SELECT 'integrity', 'claim patient != encounter patient', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim c
JOIN ictr.encounter e ON e.encounter_id = c.encounter_id
WHERE c.patient_id <> e.patient_id

-- ---------------------------------------------------------------------------
-- Uniqueness
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'uniqueness', 'duplicate patient ids', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT patient_id FROM ictr.patient GROUP BY 1 HAVING count(*) > 1) d
UNION ALL
SELECT 'uniqueness', 'duplicate encounter ids', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT encounter_id FROM ictr.encounter GROUP BY 1 HAVING count(*) > 1) d
UNION ALL
SELECT 'uniqueness', 'duplicate clinical item ids', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT item_id FROM ictr.clinical_item GROUP BY 1 HAVING count(*) > 1) d
UNION ALL
SELECT 'uniqueness', 'duplicate source rows', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT source_table, source_row FROM ictr.clinical_item
      GROUP BY 1, 2 HAVING count(*) > 1) d
UNION ALL
SELECT 'uniqueness', 'duplicate claim ids', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT claim_id FROM ictr.claim GROUP BY 1 HAVING count(*) > 1) d
UNION ALL
SELECT 'uniqueness', 'duplicate claim line ids', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'groups', NULL::TEXT
FROM (SELECT claim_line_id FROM ictr.claim_line GROUP BY 1 HAVING count(*) > 1) d

-- ---------------------------------------------------------------------------
-- Temporal
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'temporal', 'encounters stop < start', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.encounter WHERE stop_ts < start_ts
UNION ALL
SELECT 'temporal', 'items stop < start', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item WHERE stop_ts < start_ts
UNION ALL
SELECT 'temporal', 'claim lines to < from', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.claim_line WHERE to_ts < from_ts
UNION ALL
SELECT 'temporal', 'items starting before encounter', 'info', 'INFO',
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item i
JOIN ictr.encounter e ON e.encounter_id = i.encounter_id
WHERE i.start_ts < e.start_ts
UNION ALL
SELECT 'temporal', 'items starting after encounter stop', 'info', 'INFO',
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item i
JOIN ictr.encounter e ON e.encounter_id = i.encounter_id
WHERE e.stop_ts IS NOT NULL AND i.start_ts > e.stop_ts
UNION ALL
SELECT 'temporal', 'encounters with open stop', 'info', 'INFO',
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.encounter WHERE stop_ts IS NULL

-- ---------------------------------------------------------------------------
-- Domain
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'domain', 'encounter class distribution', 'info', 'INFO',
       NULL::DOUBLE, NULL::TEXT,
       string_agg(encounter_class || '=' || n::TEXT, ', ' ORDER BY encounter_class)
FROM (SELECT encounter_class, count(*) AS n FROM ictr.encounter GROUP BY 1) x
UNION ALL
SELECT 'domain', 'item type distribution', 'info', 'INFO',
       NULL::DOUBLE, NULL::TEXT,
       string_agg(item_type || '=' || n::TEXT, ', ' ORDER BY item_type)
FROM (SELECT item_type, count(*) AS n FROM ictr.clinical_item GROUP BY 1) x
UNION ALL
SELECT 'domain', 'invalid timestamp precision', 'fail',
       CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
       count(*)::DOUBLE, 'rows', NULL::TEXT
FROM ictr.clinical_item
WHERE timestamp_precision NOT IN ('date', 'datetime')

-- ---------------------------------------------------------------------------
-- Distribution
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'distribution', 'reason coverage by encounter class', 'info', 'INFO',
       NULL::DOUBLE, NULL::TEXT,
       string_agg(encounter_class || ': ' || n_with::TEXT || '/' || n::TEXT,
                  '; ' ORDER BY encounter_class)
FROM (
    SELECT encounter_class,
           count(*) AS n,
           count(*) FILTER (WHERE reason_code IS NOT NULL) AS n_with
    FROM ictr.encounter
    GROUP BY 1
) x
UNION ALL
SELECT 'distribution', 'encounters with no reason and no condition', 'info', 'INFO',
       round(100.0 * count(*) / (SELECT count(*) FROM ictr.encounter), 2),
       '%', NULL::TEXT
FROM ictr.encounter e
WHERE e.reason_code IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM ictr.clinical_item i
      WHERE i.encounter_id = e.encounter_id AND i.item_type = 'condition'
  )
UNION ALL
SELECT 'distribution', 'mean conditions per encounter with conditions', 'info', 'INFO',
       round(avg(n), 2), 'conditions', NULL::TEXT
FROM (SELECT encounter_id, count(*) AS n FROM ictr.clinical_item
      WHERE item_type = 'condition' AND encounter_id IS NOT NULL
      GROUP BY 1) x
UNION ALL
SELECT 'distribution', 'max conditions per encounter', 'info', 'INFO',
       max(n)::DOUBLE, 'conditions', NULL::TEXT
FROM (SELECT encounter_id, count(*) AS n FROM ictr.clinical_item
      WHERE item_type = 'condition' AND encounter_id IS NOT NULL
      GROUP BY 1) x

-- ---------------------------------------------------------------------------
-- Manifest
-- ---------------------------------------------------------------------------
UNION ALL
SELECT 'manifest', 'latest loader run', 'info', 'INFO',
       count(*)::DOUBLE, 'files',
       string_agg(source_file || ' (' || row_count::TEXT || ' rows)',
                  ', ' ORDER BY source_file)
FROM ictr.etl_manifest
WHERE run_id = (
    SELECT run_id FROM ictr.etl_manifest ORDER BY loaded_at DESC LIMIT 1
)

ORDER BY CASE severity WHEN 'fail' THEN 0 ELSE 1 END, category, check_name;
