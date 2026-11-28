"""Client communication profiles for Elisa drafts.

A profile is DATA: how a given kind of client likes to be written to. It never grants rights; writes still need
the lawyer's confirmation. Defaults live here; override or extend with a JSON file at LEXFLOW_AGENT_PROFILES_FILE
(same shape: {id: {...}}). Unknown/empty profile id -> 'standard' (current behaviour).
An optional ``assistant`` (name, role) means the draft is addressed to the client's personal assistant, cc the client.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional

DEFAULTS: Dict[str, Dict[str, Any]] = {
    'standard': {'label': 'Standard', 'formality': 'professional', 'length': 'medium',
                 'style': 'Professional, clear, courteous.', 'avoid': ''},
    'executive': {'label': 'Busy executive', 'formality': 'formal', 'length': 'short',
                  'style': 'Bottom line first in one sentence, then at most 3 bullets, then the single decision or action needed with a date. No small talk.',
                  'avoid': 'legal jargon, long background, more than 120 words'},
    'anxious': {'label': 'Anxious / emotional client', 'formality': 'warm', 'length': 'medium',
                'style': 'Calm, reassuring, plain words. Say what is happening, what is NOT a problem, and exactly what happens next and when. Acknowledge the stress once, briefly.',
                'avoid': 'alarming wording, worst-case scenarios, jargon, promises about outcomes'},
    'analytical': {'label': 'Detail-oriented / analytical', 'formality': 'formal', 'length': 'long',
                   'style': 'Structured and complete: numbered points, dates, amounts, document references, what is established vs still open. Give the reasoning behind each step.',
                   'avoid': 'vagueness, unexplained steps, rounding figures'},
    'low_literacy': {'label': 'Non-lawyer, plain language', 'formality': 'friendly', 'length': 'short',
                     'style': 'Very simple short sentences, everyday words, one request per message, say exactly what to bring or do and by when. Explain any unavoidable legal term in a few words.',
                     'avoid': 'legal terms without explanation, long sentences, several requests at once'},
    'hostile': {'label': 'Difficult / adversarial', 'formality': 'formal', 'length': 'short',
                'style': 'Neutral, factual, impeccably courteous and brief. Refer to documented facts and dates only. Confirm in writing what was agreed. No emotion, no concessions beyond what the lawyer instructed.',
                'avoid': 'defensiveness, speculation, opinions, anything that could be quoted out of context'},
}

_ID = re.compile(r'^[a-z0-9_]{1,32}$')


def _load() -> Dict[str, Dict[str, Any]]:
    out = {k: dict(v) for k, v in DEFAULTS.items()}
    path = os.environ.get('LEXFLOW_AGENT_PROFILES_FILE', '').strip()
    if path and os.path.isfile(path):
        try:
            extra = json.load(open(path, encoding='utf-8'))
            for k, v in (extra or {}).items():
                if isinstance(v, dict) and _ID.match(str(k)):
                    out[str(k)] = {**out.get(str(k), {}), **{a: b for a, b in v.items() if isinstance(b, (str, dict))}}
        except (OSError, ValueError):
            pass
    return out


def get(profile_id: Optional[str]) -> Dict[str, Any]:
    pid = (profile_id or 'standard').strip().lower()
    all_p = _load()
    p = all_p.get(pid) or all_p['standard']
    return {'id': pid if pid in all_p else 'standard', **p}


def ids() -> list:
    return sorted(_load())


def prompt_block(p: Dict[str, Any], assistant: Optional[Dict[str, str]] = None) -> str:
    """Instruction text appended to the system prompt. Style only: facts still come ONLY from <facts>/<document>."""
    s = (f"Recipient profile '{p.get('label')}': formality={p.get('formality')}, length={p.get('length')}. "
         f"Style: {p.get('style')}")
    if p.get('avoid'):
        s += f" Avoid: {p['avoid']}."
    a = assistant or p.get('assistant') or {}
    if isinstance(a, dict) and a.get('name'):
        s += (f" The message is addressed to the client's personal assistant {str(a['name'])[:60]}"
              f"{' (' + str(a['role'])[:40] + ')' if a.get('role') else ''}: write to them, cc the client; keep it actionable "
              "(what the client must decide/sign/attend, when, and what the assistant can prepare in advance).")
    s += (" Profile changes tone and structure ONLY. Never add facts, promises or legal conclusions because of it.")
    return s


def wrap_template(text: str, p: Dict[str, Any], lang: str, assistant: Optional[Dict[str, str]] = None) -> str:
    """Offline (no model) adjustment: greeting line and short-form trimming. Deterministic and safe."""
    a = assistant or p.get('assistant') or {}
    lines = text.splitlines()
    if isinstance(a, dict) and a.get('name'):
        pre = (f"A/To: {a['name']} (assistente di / assistant to the client)" if lang == 'it' else f"To: {a['name']} (assistant to the client)")
        for i, ln in enumerate(lines):
            if ln.strip() == '' and i > 0:
                lines.insert(i + 1, pre)
                break
    return '\n'.join(lines)
