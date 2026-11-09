from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from crm.agent import profiles, guard, intents, llm


def test_five_plus_standard_profiles_exist():
    assert {'standard', 'executive', 'anxious', 'analytical', 'low_literacy', 'hostile'} <= set(profiles.ids())


def test_unknown_profile_falls_back_to_standard():
    assert profiles.get('nope')['id'] == 'standard' and profiles.get(None)['id'] == 'standard'


def test_guard_rejects_unknown_profile_and_accepts_known():
    ok = guard.validate_tool_call('draft_document', {'kind': 'client_update', 'caseid': 1, 'profile': 'Executive'})
    assert ok['profile'] == 'executive'
    with pytest.raises(guard.AgentGuardError):
        guard.validate_tool_call('draft_document', {'kind': 'client_update', 'caseid': 1, 'profile': 'x; drop table'})


def test_profile_file_extends_and_revokes(tmp_path, monkeypatch):
    f = tmp_path / 'p.json'
    f.write_text('{"vip": {"label": "VIP", "style": "Concierge tone."}}')
    monkeypatch.setenv('LEXFLOW_AGENT_PROFILES_FILE', str(f))
    assert 'vip' in profiles.ids()
    monkeypatch.delenv('LEXFLOW_AGENT_PROFILES_FILE')
    assert 'vip' not in profiles.ids()


def test_prompt_block_has_assistant_and_no_fact_license():
    b = profiles.prompt_block(profiles.get('executive'), {'name': 'Maria Rossi'})
    assert 'Maria Rossi' in b and 'ONLY' in b and 'Never add facts' in b


def test_strategy_ignores_profile(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, 'complete', lambda s, u, max_tokens=0: seen.update(s=s) or 'ok')
    llm.polish_draft('strategy', 'en', 'b', {}, '', 'PROFILE-MARKER')
    assert 'PROFILE-MARKER' not in seen['s']
    llm.polish_draft('client_update', 'en', 'b', {}, '', 'PROFILE-MARKER')
    assert 'PROFILE-MARKER' in seen['s']


def test_chat_phrasing_selects_profile_and_assistant():
    assert intents.draft_profile('draft client update for matter X, anxious client') == 'anxious'
    assert intents.draft_profile('draft update for matter X profile: executive') == 'executive'
    assert intents.draft_profile('draft client update for matter X') == ''
    assert intents.draft_assistant('draft update for matter X assistant: Maria Rossi') == 'Maria Rossi'


def test_banner_deduped_once_on_top():
    from crm.agent.tools import _dedupe_banner
    out = _dedupe_banner("DRAFT — for lawyer review and signature before sending\n\nSubject: x\n\nbody\n\n[Draft — for lawyer review and signature before sending]")
    assert out.lower().count('for lawyer review') == 1 and out.startswith('DRAFT')
    assert _dedupe_banner('Subject: y\n\nbody') == 'Subject: y\n\nbody'  # no banner: left alone
    ok = "DRAFT — for lawyer review and signature before sending\n\nSubject: z"
    assert _dedupe_banner(ok) == ok
