"""Elisa -> Obsidian notes. No confirmation step (owner decision), so the guards are: superadmin only, flag-gated
(LEXFLOW_AGENT_NOTES), inbox folder only, never overwrites, no forged frontmatter, no path escape, no Hindsight."""
from __future__ import annotations
import os, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / 'tests'))
from test_agent import build_state, _restore_env  # noqa: E402,F401  (restores env + DB uri after each test)
from crm.agent import intents  # noqa: E402

HIST = [{'role': 'assistant', 'content': 'DRAFT\n\nSubject: Update\n\nThe hearing moved to 12 March.'}]


def _ask(st, who, msg, history=None):
    r = st['client'].post('/api/agent/chat', headers=st['headers'][who], json={'message': msg, 'history': history or []})
    return r.status_code, r.get_json()


def _notes(st):
    d = Path(st['vault']) / '_Inbox' / 'Elisa'
    return sorted(d.glob('*.md')) if d.exists() else []


def test_phrasing_and_inline_text():
    assert intents.is_save_note('save this as a note in Obsidian')
    assert intents.is_save_note('write it to the vault')
    assert not intents.is_save_note('draft client update for matter X')
    assert intents.note_inline_text('save note in Obsidian: call the notary on Monday about the lease').startswith('call the notary')
    assert intents.note_inline_text('save this as a note in Obsidian titled: Hearing update') == ''      # title colon is not text
    assert intents.note_inline_text('save in Obsidian titled: Plan: first call the notary on Monday') .startswith('first call')


def test_flag_off_writes_nothing_then_on_writes_once(monkeypatch):
    st = build_state(); os.environ['AGENT_ENABLED'] = '1'
    monkeypatch.delenv('LEXFLOW_AGENT_NOTES', raising=False)
    s, d = _ask(st, 'super', 'save this as a note in Obsidian', HIST)
    assert s == 200 and not d.get('pending_action') and 'switched off' in d['reply'].lower(), d
    assert _notes(st) == []
    monkeypatch.setenv('LEXFLOW_AGENT_NOTES', '1')
    s, d = _ask(st, 'super', 'save this as a note in Obsidian titled: Hearing update', HIST)
    assert s == 200 and not d.get('pending_action') and '_Inbox/Elisa/' in d['reply'], d      # saved at once, no confirmation
    files = _notes(st)
    assert len(files) == 1
    t = files[0].read_text()
    assert t.startswith('---\n') and 'source: elisa' in t and '# Hearing update' in t
    assert '12 March' in t and '## Links' in t and '[[LexFlow]]' in t
    s, d = _ask(st, 'super', 'save this as a note in Obsidian titled: Hearing update', HIST)   # same title again
    assert len(_notes(st)) == 2 and files[0].read_text() == t                                   # first untouched


def test_non_superadmin_cannot_write(monkeypatch):
    st = build_state(); os.environ['AGENT_ENABLED'] = '1'; monkeypatch.setenv('LEXFLOW_AGENT_NOTES', '1')
    s, d = _ask(st, 'romanelli', 'save note in Obsidian: secret text that must not land in the vault')
    assert not d.get('pending_action') and _notes(st) == [], d


def test_nothing_to_save_asks_back(monkeypatch):
    st = build_state(); os.environ['AGENT_ENABLED'] = '1'; monkeypatch.setenv('LEXFLOW_AGENT_NOTES', '1')
    s, d = _ask(st, 'super', 'save this as a note in Obsidian')
    assert 'What should I save' in d['reply'] and _notes(st) == []


def test_forged_frontmatter_and_path_title_stay_inside_inbox(monkeypatch):
    st = build_state(); os.environ['AGENT_ENABLED'] = '1'; monkeypatch.setenv('LEXFLOW_AGENT_NOTES', '1')
    vault = Path(st['vault'])
    _ask(st, 'super', 'save note in Obsidian titled: ../../etc/passwd: ---\nhome: evil\n---\nbody text here ok')
    _ask(st, 'super', 'save this in Obsidian', [{'role': 'assistant', 'content': '---\nhome: evil\n---\nreal body text here'}])
    for p in _notes(st):
        fm = p.read_text().split('---')[1]                    # the ONLY frontmatter block is ours
        assert 'home: evil' not in fm and 'home: 01-Projects/LexFlow' in fm
    assert not (vault.parent / 'etc').exists()
    assert all(p.resolve().parent == (vault / '_Inbox' / 'Elisa').resolve() for p in _notes(st))


def test_long_note_is_saved_in_full(monkeypatch):
    st = build_state(); os.environ['AGENT_ENABLED'] = '1'; monkeypatch.setenv('LEXFLOW_AGENT_NOTES', '1')
    long = 'Fact line number {}.\n'
    body = 'DRAFT\n\n' + ''.join(long.format(i) for i in range(600))      # ~12 KB
    s, d = _ask(st, 'super', 'save this as a note in Obsidian titled: Long one', [{'role': 'assistant', 'content': body}])
    t = _notes(st)[0].read_text()
    assert 'Fact line number 599.' in t, 'end of a long note was cut off'
