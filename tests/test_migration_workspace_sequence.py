"""Regression: migration 3a6b84c5d9f2 seeds workspaces with explicit id=1.

On a fresh PostgreSQL the serial sequence must be advanced, otherwise the next
workspace INSERT raises UniqueViolation on workspaces_pkey (id)=(1).

Real migrations are run (``flask db upgrade``) against a throwaway DB:
 - PostgreSQL via the optional ``pgserver`` package (skipped when unavailable)
 - SQLite (always)
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import sqlalchemy as sa

REPO = Path(__file__).resolve().parents[1]


def _upgrade(uri):
    env = dict(os.environ, DATABASE_URL=uri)
    r = subprocess.run(
        [sys.executable, '-m', 'flask', '--app', 'app.py', 'db', 'upgrade'],
        capture_output=True, text=True, cwd=str(REPO), env=env, timeout=400,
    )
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-2500:]


def _insert_second_workspace(uri):
    eng = sa.create_engine(uri)
    with eng.begin() as c:
        c.execute(sa.text(
            "INSERT INTO workspaces (name, slug, description, is_active) "
            "VALUES ('Second Firm', 'second-firm', '', :t)"), {'t': True})
        ids = [r[0] for r in c.execute(sa.text("SELECT id FROM workspaces ORDER BY id"))]
    eng.dispose()
    return ids


def test_sqlite_second_workspace_after_upgrade(tmp_path):
    uri = f"sqlite:///{tmp_path / 'fresh.db'}"
    _upgrade(uri)
    assert _insert_second_workspace(uri) == [1, 2]


def test_postgres_second_workspace_after_upgrade():
    pgserver = pytest.importorskip('pgserver')
    datadir = tempfile.mkdtemp(prefix='lexflow_pg_seq_')
    srv = pgserver.get_server(datadir, cleanup_mode='delete')
    try:
        srv.psql('CREATE DATABASE lexflow_seqtest;')
        from urllib.parse import urlsplit, urlunsplit
        p = urlsplit(srv.get_uri())
        uri = urlunsplit((p.scheme, p.netloc, '/lexflow_seqtest', p.query, p.fragment))
        _upgrade(uri)
        assert _insert_second_workspace(uri) == [1, 2]
    finally:
        srv.cleanup()
