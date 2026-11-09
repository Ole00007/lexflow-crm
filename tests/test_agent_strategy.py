from __future__ import annotations
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crm.agent import guard, llm, drafts


def test_read_cap_default_and_env(monkeypatch):
    monkeypatch.delenv('LEXFLOW_AGENT_READ_MAX_CHARS', raising=False)
    assert guard.validate_tool_call('read_document', {'query': 'x', 'max_chars': 99999})['max_chars'] == 3000
    monkeypatch.setenv('LEXFLOW_AGENT_READ_MAX_CHARS', '20000')
    assert guard.validate_tool_call('read_document', {'query': 'x', 'max_chars': 99999})['max_chars'] == 20000
    monkeypatch.setenv('LEXFLOW_AGENT_READ_MAX_CHARS', '999999')
    assert guard.read_cap() == 30000
    monkeypatch.setenv('LEXFLOW_AGENT_READ_MAX_CHARS', 'junk')
    assert guard.read_cap() == 3000


def test_strategy_kind_allowed_and_bad_kind_rejected():
    ok = guard.validate_tool_call('draft_document', {'kind': 'strategy', 'language': 'en', 'caseid': 1})
    assert ok['kind'] == 'strategy'
    try:
        guard.validate_tool_call('draft_document', {'kind': 'delete_all', 'language': 'en', 'caseid': 1})
        assert False
    except guard.AgentGuardError:
        pass
    assert 'strategy' in drafts.KINDS


def test_strategy_prompt_used(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, 'complete', lambda s, u, max_tokens=0: seen.update(s=s, t=max_tokens) or 'ok')
    llm.polish_draft('strategy', 'en', 'base', {'a': 1})
    assert 'Evidence gaps' in seen['s'] and 'INTERNAL' in seen['s'] and seen['t'] >= 1500


def test_strategy_phrasing_is_a_draft_intent():
    from crm.agent import intents
    for g in ('Draft a strategy proposal for matter Rasing separazione', 'Prepara una strategia per la pratica Rasing',
              'write a strategic note for matter X'):
        assert intents.is_draft(g), g
        assert intents.draft_kind(g) == 'strategy', g
    assert intents.draft_kind('draft client update for matter X') == 'client_update'


def test_strategy_token_budget_is_generous_and_configurable(monkeypatch):
    monkeypatch.delenv('LEXFLOW_AGENT_LLM_STRATEGY_TOKENS', raising=False)
    assert llm.strategy_tokens() == 8000
    monkeypatch.setenv('LEXFLOW_AGENT_LLM_STRATEGY_TOKENS', '100')
    assert llm.strategy_tokens() == 1800          # floor
    monkeypatch.setenv('LEXFLOW_AGENT_LLM_STRATEGY_TOKENS', 'x')
    assert llm.strategy_tokens() == 8000
    seen = {}
    monkeypatch.setattr(llm, 'complete', lambda s, u, max_tokens=0: seen.update(t=max_tokens) or 'ok')
    llm.polish_draft('strategy', 'en', 'b', {})
    assert seen['t'] == 8000


def test_large_strategy_result_is_not_truncated_but_default_cap_still_applies():
    big = {'found': True, 'draft': 'x' * 9000}
    assert 'truncated' in guard.wrap_untrusted_data(big)['untrusted_data']            # default cap unchanged
    assert guard.wrap_untrusted_data(big, limit=20000)['untrusted_data'].get('found') is True
    huge = {'found': True, 'draft': 'x' * 30000}
    assert guard.wrap_untrusted_data(huge, limit=20000)['untrusted_data'].get('truncated') is True
