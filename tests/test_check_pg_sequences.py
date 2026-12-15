"""Regression for scripts/check_pg_sequences.py (the prod-verifiable workspaces_id_seq check).

Builds a throwaway PostgreSQL (optional ``pgserver``; skipped when unavailable),
reproduces the bug (explicit-id insert leaves the sequence behind), and asserts the
script reports it (exit 1), repairs it with --fix, and then passes (exit 0).
"""
import importlib.util
import tempfile
from pathlib import Path

import pytest
import sqlalchemy as sa

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_pg_sequences.py'


def _load():
    spec = importlib.util.spec_from_file_location('check_pg_sequences', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_detects_and_repairs_lagging_sequence():
    pgserver = pytest.importorskip('pgserver')
    mod = _load()
    srv = pgserver.get_server(tempfile.mkdtemp(prefix='lexflow_seqchk_'), cleanup_mode='delete')
    try:
        uri = srv.get_uri()
        eng = sa.create_engine(uri)
        with eng.begin() as c:
            c.execute(sa.text("CREATE TABLE workspaces (id SERIAL PRIMARY KEY, slug text)"))
            c.execute(sa.text("INSERT INTO workspaces (id, slug) VALUES (1, 'lexflow')"))  # explicit id: seq stays at 1/not called
        assert mod.main(['--url', uri]) == 1           # BEHIND detected, read-only
        assert mod.main(['--url', uri]) == 1           # still behind: default mode never writes
        assert mod.main(['--url', uri, '--fix']) == 0  # repaired
        assert mod.main(['--url', uri]) == 0           # now OK
        with eng.begin() as c:                         # the real symptom is gone
            c.execute(sa.text("INSERT INTO workspaces (slug) VALUES ('second')"))
        eng.dispose()
    finally:
        srv.cleanup()


def test_rejects_non_postgres(tmp_path):
    mod = _load()
    assert mod.main(['--url', f"sqlite:///{tmp_path/'x.db'}"]) == 2
