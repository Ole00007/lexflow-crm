#!/usr/bin/env python3
"""Verify (and optionally repair) PostgreSQL serial sequences vs. table data.

Why: a row inserted with an explicit id (e.g. the workspaces seed, id=1) does not
advance the serial sequence, so the next ORM INSERT fails with
``UniqueViolation ... workspaces_pkey``. This checks EVERY public table that has
an ``id`` column backed by a sequence: next sequence value must be > max(id).

Usage (read-only by default, safe against production):
    DATABASE_URL=postgresql://... python scripts/check_pg_sequences.py
    python scripts/check_pg_sequences.py --url postgresql://...
    python scripts/check_pg_sequences.py --fix      # setval(seq, max(id)) where behind

Exit codes: 0 = all OK (or fixed), 1 = at least one sequence behind, 2 = not Postgres / error.
Never prints the connection string or any row data.
"""
import argparse
import os
import sys

import sqlalchemy as sa

_TABLES = """
SELECT c.table_name
FROM information_schema.columns c
JOIN information_schema.tables t
  ON t.table_schema = c.table_schema AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE'
WHERE c.table_schema = 'public' AND c.column_name = 'id'
ORDER BY c.table_name
"""


def check(engine, fix=False):
    """Return a list of dicts: table, sequence, max_id, next_value, ok, fixed."""
    if engine.dialect.name != 'postgresql':
        raise SystemExit(2)
    results = []
    with engine.begin() as conn:
        for (table,) in conn.execute(sa.text(_TABLES)).fetchall():
            seq = conn.execute(
                sa.text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': f'public.{table}'}
            ).scalar()
            if not seq:
                continue
            max_id = conn.execute(sa.text(f'SELECT COALESCE(MAX(id), 0) FROM "{table}"')).scalar()
            last, is_called = conn.execute(sa.text(f'SELECT last_value, is_called FROM {seq}')).one()
            nxt = last + 1 if is_called else last
            ok = nxt > max_id
            fixed = False
            if not ok and fix:
                conn.execute(sa.text("SELECT setval(CAST(:s AS regclass), :v)"), {'s': seq, 'v': max_id})
                fixed = True
            results.append(dict(table=table, sequence=seq, max_id=max_id,
                                next_value=nxt, ok=ok, fixed=fixed))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--url', default=os.environ.get('DATABASE_URL'))
    ap.add_argument('--fix', action='store_true', help='advance lagging sequences (WRITES)')
    a = ap.parse_args(argv)
    if not a.url:
        print('ERROR: set DATABASE_URL or pass --url', file=sys.stderr)
        return 2
    url = a.url.replace('postgres://', 'postgresql://', 1)
    engine = sa.create_engine(url)
    if engine.dialect.name != 'postgresql':
        print('ERROR: not a PostgreSQL URL (nothing to check on SQLite)', file=sys.stderr)
        return 2
    rows = check(engine, fix=a.fix)
    bad = [r for r in rows if not r['ok']]
    for r in rows:
        tag = 'FIXED' if r['fixed'] else ('OK   ' if r['ok'] else 'BEHIND')
        print(f"{tag} {r['table']:<28} max(id)={r['max_id']:<8} next_seq={r['next_value']}")
    print(f"checked {len(rows)} sequences, {len(bad)} behind" + (' (all repaired)' if a.fix and bad else ''))
    return 0 if (not bad or a.fix) else 1


if __name__ == '__main__':
    sys.exit(main())
