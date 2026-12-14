"""Legacy ``strattester_jobs`` -> ``math_backtest_jobs`` copy (read-only on legacy, idempotent).

Unit tests use a recording fake connection. ``test_postgres_*`` run against a
real PostgreSQL only when ``MATH_BACKTEST_TEST_POSTGRES_DSN`` is set (each test
works in its own throwaway schema and drops only that schema).
"""
import json
import os
import re
import uuid

import pytest

from math_backtest.engine.jobs import Job, JobState
from math_backtest.persistence.legacy_jobs import migrate_legacy_jobs
from math_backtest.persistence.postgres_state_store import PostgresStateStore


class Cursor:
    def __init__(self, con):
        self.con = con; self.rowcount = 0; self.result = None

    def __enter__(self): return self

    def __exit__(self, *a): pass

    def execute(self, sql, args=None):
        self.con.sql.append(sql)
        if 'to_regclass' in sql:
            self.result = [(self.con.legacy is not None,)]
        elif sql.startswith('SELECT count(*) FROM strattester_jobs'):
            self.result = [(len(self.con.legacy),)]
        elif sql.startswith('INSERT INTO math_backtest_jobs'):
            self.rowcount = 0
            for key, payload in sorted(self.con.legacy.items()):
                if key not in self.con.target:
                    self.con.target[key] = neutral(payload); self.rowcount += 1
        elif sql.startswith('SELECT l.id'):
            self.result = [(k,) for k in sorted(self.con.legacy)
                           if k in self.con.target and self.con.target[k] != neutral(self.con.legacy[k])]
        elif sql.startswith('SELECT id FROM strattester_jobs WHERE'):
            self.result = [(k,) for k in sorted(self.con.legacy)
                           if self.con.legacy[k].get('state') in ('LEASED', 'RUNNING')]

    def fetchone(self): return self.result[0]

    def fetchall(self): return list(self.result)


def neutral(payload):
    """Independent oracle of the copy rule: no legacy lease authority survives."""
    if payload.get('state') not in ('LEASED', 'RUNNING'):
        return payload
    return {**payload, 'state': 'RETRYABLE', 'lease_owner': None, 'lease_until': None,
            'lease_token': int(payload.get('lease_token') or 0) + 1, 'error': 'LEGACY_LEASE_NEUTRALIZED'}


class Con:
    def __init__(self, legacy=None, target=None):
        self.legacy = legacy; self.target = dict(target or {}); self.sql = []; self.commits = 0

    def cursor(self): return Cursor(self)

    def commit(self): self.commits += 1

    def rollback(self): pass


def _writes_legacy(sql):
    return re.search(r'\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM|DROP|TRUNCATE|ALTER\s+TABLE)\s+(TABLE\s+)?(IF\s+EXISTS\s+)?strattester_jobs\b',
                     sql, re.I) is not None


def test_missing_legacy_table_is_a_noop_receipt():
    con = Con(legacy=None)
    receipt = migrate_legacy_jobs(con)
    assert receipt['legacy_present'] is False and receipt['copied'] == 0 and con.commits == 1
    assert receipt['lease_neutralized_ids'] == []


def test_active_legacy_lease_is_not_carried_over_but_identity_is():
    legacy = {'a': {'state': 'RUNNING', 'lease_owner': 'pc1', 'lease_until': 9e12, 'lease_token': 4,
                    'symbol': 'BTCUSDT', 'attempts': 2},
              'b': {'state': 'LEASED', 'lease_owner': 'pc2', 'lease_until': 9e12},
              'c': {'state': 'READY'}}
    con = Con(legacy=dict(legacy))
    receipt = migrate_legacy_jobs(con)
    assert receipt['lease_neutralized_ids'] == ['a', 'b'] and receipt['conflicting_ids'] == []
    a = con.target['a']
    assert (a['state'], a['lease_owner'], a['lease_until'], a['lease_token']) == ('RETRYABLE', None, None, 5)
    assert (a['symbol'], a['attempts'], a['error']) == ('BTCUSDT', 2, 'LEGACY_LEASE_NEUTRALIZED')
    assert con.target['b']['lease_token'] == 1 and con.target['c'] == {'state': 'READY'}
    again = migrate_legacy_jobs(con)
    assert (again['copied'], again['conflicting_ids']) == (0, [])
    assert con.legacy == legacy


def test_copy_is_idempotent_read_only_and_never_overwrites():
    legacy = {'a': {'state': 'READY'}, 'b': {'state': 'COMPLETE'}, 'c': {'state': 'READY'}}
    con = Con(legacy=dict(legacy), target={'c': {'state': 'FAILED'}})
    first = migrate_legacy_jobs(con)
    assert (first['legacy_rows'], first['copied'], first['already_present']) == (3, 2, 1)
    assert first['conflicting_ids'] == ['c'] and con.target['c'] == {'state': 'FAILED'}
    second = migrate_legacy_jobs(con)
    assert (second['copied'], second['already_present']) == (0, 3)
    assert con.legacy == legacy
    assert not any(_writes_legacy(sql) for sql in con.sql)


def test_store_uses_math_backtest_jobs_table():
    import inspect
    import math_backtest.persistence.postgres_state_store as module
    source = inspect.getsource(module)
    assert not re.search(r'(FROM|INTO|UPDATE|EXISTS)\s+strattester_jobs\b', source)
    assert re.search(r'CREATE TABLE IF NOT EXISTS math_backtest_jobs\(', source)


DSN = os.environ.get('MATH_BACKTEST_TEST_POSTGRES_DSN')
needs_pg = pytest.mark.skipif(not DSN, reason='MATH_BACKTEST_TEST_POSTGRES_DSN not set')


@pytest.fixture
def pg_schema():
    psycopg = pytest.importorskip('psycopg')
    from psycopg.conninfo import make_conninfo
    schema = 'mbt_' + uuid.uuid4().hex[:12]
    admin = psycopg.connect(DSN, autocommit=True)
    admin.execute(f'CREATE SCHEMA {schema}')
    try:
        yield psycopg, make_conninfo(DSN, options=f'-c search_path={schema}'), admin, schema
    finally:
        admin.execute(f'DROP SCHEMA {schema} CASCADE')
        admin.close()


@needs_pg
def test_postgres_legacy_copy_is_read_only_and_idempotent(pg_schema):
    psycopg, dsn, admin, schema = pg_schema
    legacy = [Job.new('backtest', symbol='BTCUSDT', state=JobState.READY) for _ in range(3)]
    admin.execute(f'CREATE TABLE {schema}.strattester_jobs(id TEXT PRIMARY KEY,payload JSONB NOT NULL)')
    for job in legacy:
        payload = PostgresStateStore._encode(job)
        admin.execute(f'INSERT INTO {schema}.strattester_jobs(id,payload) VALUES(%s,%s::jsonb)',
                      (job.id, json.dumps(payload)))
    before = admin.execute(f'SELECT id,payload FROM {schema}.strattester_jobs ORDER BY id').fetchall()
    store = PostgresStateStore.connect(dsn)
    try:
        newer = legacy[0].with_state(JobState.COMPLETE)
        store.put_job(newer)
        first = store.migrate_legacy_jobs()
        assert (first['legacy_rows'], first['copied'], first['already_present']) == (3, 2, 1)
        assert first['conflicting_ids'] == [legacy[0].id]
        second = store.migrate_legacy_jobs()
        assert (second['copied'], second['already_present'], second['conflicting_ids']) == (0, 3, [legacy[0].id])
        assert store.get_job(legacy[0].id) == newer
        assert {j.id for j in store.list_jobs()} == {j.id for j in legacy}
        assert store.get_job(legacy[1].id) == legacy[1]
        claimed = store.claim_ready_jobs('w', 5, now=1.0)
        assert {j.id for j in claimed} == {legacy[1].id, legacy[2].id}
    finally:
        store.close()
    after = admin.execute(f'SELECT id,payload FROM {schema}.strattester_jobs ORDER BY id').fetchall()
    assert after == before


@needs_pg
def test_postgres_legacy_running_job_has_no_lease_authority_in_math(pg_schema):
    psycopg, dsn, admin, schema = pg_schema
    job = Job.new('backtest', symbol='BTCUSDT', state=JobState.READY)
    running = job.with_state(JobState.RUNNING, lease_owner='pc1', lease_until=9e12, lease_token=4)
    admin.execute(f'CREATE TABLE {schema}.strattester_jobs(id TEXT PRIMARY KEY,payload JSONB NOT NULL)')
    admin.execute(f'INSERT INTO {schema}.strattester_jobs(id,payload) VALUES(%s,%s::jsonb)',
                  (job.id, json.dumps(PostgresStateStore._encode(running))))
    store = PostgresStateStore.connect(dsn)
    try:
        receipt = store.migrate_legacy_jobs()
        assert receipt['lease_neutralized_ids'] == [job.id] and receipt['conflicting_ids'] == []
        # the legacy owner/token is no fence in Math, even for a worker reusing the name
        assert store.lease_valid(job.id, 'pc1', 4, now=1.0) is False
        copied = store.get_job(job.id)
        assert (copied.state, copied.lease_owner, copied.lease_token) == (JobState.RETRYABLE, None, 5)
        claimed = store.claim_ready_jobs('pc1', 1, now=1.0)
        assert [j.id for j in claimed] == [job.id] and claimed[0].lease_token == 6
        assert store.migrate_legacy_jobs()['conflicting_ids'] == [job.id]  # Math has moved on: Math row wins
    finally:
        store.close()


@needs_pg
def test_postgres_without_legacy_table_never_creates_it(pg_schema):
    psycopg, dsn, admin, schema = pg_schema
    store = PostgresStateStore.connect(dsn)
    try:
        assert store.migrate_legacy_jobs()['legacy_present'] is False
    finally:
        store.close()
    tables = {r[0] for r in admin.execute(
        'SELECT table_name FROM information_schema.tables WHERE table_schema=%s', (schema,)).fetchall()}
    assert 'math_backtest_jobs' in tables and 'strattester_jobs' not in tables
