"""The per-workspace kill switch must stop chat and runs, not only draft creation.

Regression: the switch was consulted only in agent_drafts.create_draft, so a
lawyer who flipped it could keep chatting with Elisa and keep approving actions
while the UI said "paused".
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

import pytest  # noqa: E402

from test_agent import build_state  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_env():
    from crm.config import Config
    snap = dict(os.environ)
    uri = Config.SQLALCHEMY_DATABASE_URI
    yield
    Config.SQLALCHEMY_DATABASE_URI = uri
    os.environ.clear()
    os.environ.update(snap)


def _engage(c, headers, engaged=True):
    # route semantics: {'enabled': False} -> kill switch ENGAGED
    r = c.post('/api/agent/policies/kill-switch', headers=headers, json={'enabled': not engaged})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_kill_switch_blocks_chat_and_runs():
    st = build_state()
    os.environ['AGENT_ENABLED'] = '1'   # build_state disables the agent by default
    c = st['client']
    h = st['headers']['super']

    assert _engage(c, h, engaged=True)['kill_switch'] is True

    chat = c.post('/api/agent/chat', headers=h, json={'message': 'Show my open tasks'})
    assert chat.status_code == 403, chat.get_data(as_text=True)
    assert 'paused' in (chat.get_json() or {}).get('error', ''), 'the bubble needs a reason it can read'

    run = c.post('/api/agent/runs', headers=h, json={'goal': 'List tasks'})
    assert run.status_code == 403, run.get_data(as_text=True)

    # read-only state stays visible to the operator
    assert c.get('/api/agent/runs', headers=h).status_code == 200

    assert _engage(c, h, engaged=False)['kill_switch'] is False
    back = c.post('/api/agent/chat', headers=h, json={'message': 'Show my open tasks'})
    assert back.status_code == 200, back.get_data(as_text=True)
