"""One-way, read-only copy of legacy ``strattester_jobs`` rows into ``math_backtest_jobs``.

The backtest job table was ``strattester_jobs`` in Strattester and in Grid's
``grid/backtest``; in Math it is ``math_backtest_jobs`` (owner decision D7).
``migrate_legacy_jobs`` copies rows from a legacy table if one is visible on
the connection's ``search_path``:

* the legacy table is only read (``to_regclass`` and ``SELECT``); it is never
  updated, deleted, truncated, renamed or dropped;
* it is idempotent: rows whose ``id`` already exists in ``math_backtest_jobs``
  are left untouched (``ON CONFLICT (id) DO NOTHING``), so a re-run copies 0;
* a row whose id exists in both tables with a different payload is reported in
  ``conflicting_ids`` and never overwritten (the Math row wins);
* it runs in one transaction and commits only on success.

The connection is a psycopg (3) connection or anything with the same
``cursor()``/``commit()``/``rollback()`` surface. Nothing calls this
automatically; operators run it once per database and keep the receipt.
"""
from __future__ import annotations

LEGACY_TABLE = 'strattester_jobs'
TARGET_TABLE = 'math_backtest_jobs'
RECEIPT_SCHEMA = 'math.backtest.legacy-jobs-migration.v1'

CREATE_TARGET_SQL = 'CREATE TABLE IF NOT EXISTS math_backtest_jobs(id TEXT PRIMARY KEY,payload JSONB NOT NULL)'
LEGACY_PRESENT_SQL = "SELECT to_regclass('strattester_jobs') IS NOT NULL"
LEGACY_COUNT_SQL = 'SELECT count(*) FROM strattester_jobs'
COPY_SQL = ('INSERT INTO math_backtest_jobs(id,payload) '
            'SELECT id,payload::jsonb FROM strattester_jobs ORDER BY id '
            'ON CONFLICT(id) DO NOTHING')
CONFLICTS_SQL = ('SELECT l.id FROM strattester_jobs l JOIN math_backtest_jobs m ON m.id=l.id '
                 'WHERE m.payload IS DISTINCT FROM l.payload::jsonb ORDER BY l.id')


def migrate_legacy_jobs(con):
    """Copy legacy ``strattester_jobs`` rows into ``math_backtest_jobs``; return a receipt."""
    try:
        with con.cursor() as cur:
            # COUNT, copy and conflict receipt must observe one source snapshot.
            # READ COMMITTED could copy rows appended after COUNT and report a
            # negative already_present count. Concurrent target conflicts may
            # instead abort this repeatable-read transaction for an explicit retry.
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            cur.execute(CREATE_TARGET_SQL)
            cur.execute(LEGACY_PRESENT_SQL)
            present = bool(cur.fetchone()[0])
            if not present:
                receipt = {'schema': RECEIPT_SCHEMA, 'legacy_table': LEGACY_TABLE,
                           'target_table': TARGET_TABLE, 'legacy_present': False,
                           'legacy_rows': 0, 'copied': 0, 'already_present': 0,
                           'conflicting_ids': []}
            else:
                cur.execute(LEGACY_COUNT_SQL)
                legacy_rows = int(cur.fetchone()[0])
                cur.execute(COPY_SQL)
                copied = int(cur.rowcount)
                cur.execute(CONFLICTS_SQL)
                conflicts = [row[0] for row in cur.fetchall()]
                receipt = {'schema': RECEIPT_SCHEMA, 'legacy_table': LEGACY_TABLE,
                           'target_table': TARGET_TABLE, 'legacy_present': True,
                           'legacy_rows': legacy_rows, 'copied': copied,
                           'already_present': legacy_rows - copied,
                           'conflicting_ids': conflicts}
        con.commit()
        return receipt
    except Exception:
        con.rollback()
        raise
