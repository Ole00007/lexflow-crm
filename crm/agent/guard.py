from __future__ import annotations

import json
import os
from datetime import date, datetime
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List

from flask import abort

MAX_STEPS = 8
MAX_TOOL_CALLS = 12
MAX_TOOL_RESULT_BYTES = 4096
_SENSITIVE_KEYS = {'token', 'password', 'authorization'}


class AgentGuardError(ValueError):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    requires_approval: bool
    required: tuple
    optional: tuple


TOOL_SPECS = {
    'list_matters': ToolSpec('list_matters', False, (), ('query', 'status', 'limit')),
    'get_gantt_tasks': ToolSpec('get_gantt_tasks', False, (), ('query', 'limit')),
    'get_task_docs': ToolSpec('get_task_docs', False, ('task_id',), ()),
    'get_open_flags': ToolSpec('get_open_flags', False, (), ('task_id',)),
    'get_calendar': ToolSpec('get_calendar', False, (), ('caseid', 'event_type', 'date_from', 'date_to', 'deadline_events')),
    'next_actions': ToolSpec('next_actions', False, (), ('case_id', 'matter_id', 'query')),
    'flag_lawyer': ToolSpec('flag_lawyer', True, ('task_id', 'reason'), ()),
    'update_task_status': ToolSpec('update_task_status', True, ('task_id', 'status'), ()),
    'list_documents': ToolSpec('list_documents', False, (), ('query', 'caseid')),
    'read_document': ToolSpec('read_document', False, ('query',), ('caseid', 'max_chars')),
    'summarize_document': ToolSpec('summarize_document', False, ('query',), ('caseid',)),
    'draft_document': ToolSpec('draft_document', False, ('kind', 'caseid'), ('language', 'note', 'profile', 'assistant')),
    'list_tasks': ToolSpec('list_tasks', False, (), ('query', 'status', 'limit')),
    'create_task': ToolSpec('create_task', True, ('title', 'caseid'), ('description', 'duedate', 'startdate', 'priority', 'userid')),
    'create_calendar_event': ToolSpec('create_calendar_event', True, ('title', 'start_datetime'), ('end_datetime', 'caseid', 'event_type', 'location', 'description')),
    'save_note': ToolSpec('save_note', False, ('title', 'body'), ('caseid', 'matter')),
    'draft_notification': ToolSpec('draft_notification', True, ('subject', 'body'), ('recipient', 'token', 'authorization')),
}


def is_agent_enabled() -> bool:
    return os.environ.get('AGENT_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


def ensure_agent_enabled() -> None:
    if not is_agent_enabled():
        abort(404)


KILL_SWITCH_KEY = '__kill_switch__'


def kill_switch_engaged(workspace_id) -> bool:
    """True when the per-workspace kill switch is engaged (agent paused)."""
    if workspace_id is None:
        return False
    from ..models.agent_policy import AgentPolicy
    row = AgentPolicy.query.filter_by(workspace_id=workspace_id, event_key=KILL_SWITCH_KEY).first()
    return bool(row and row.enabled)


def ensure_workspace_not_killed(workspace_id) -> None:
    """Hard stop for a paused workspace.

    The switch used to be consulted only when creating drafts, so a lawyer who
    flipped it could keep chatting with Elisa and keep approving actions — the UI
    said "paused" while she kept working. Every write-generating agent route now
    calls this; read-only routes stay open so the operator can still see state.
    """
    if kill_switch_engaged(workspace_id):
        abort(403, description='The agent is paused for this workspace (kill switch engaged)')


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).strip().lower() in _SENSITIVE_KEYS:
                continue
            out[key] = redact_sensitive(item)
        return out
    if isinstance(value, list):
        return [redact_sensitive(v) for v in value]
    return value


def _require_int(args: Dict[str, Any], key: str) -> int:
    try:
        value = int(args[key])
    except Exception as exc:
        raise AgentGuardError(f'{key} must be an integer') from exc
    return value


def _require_str(args: Dict[str, Any], key: str, max_len: int = 500) -> str:
    value = args.get(key)
    if value is None:
        raise AgentGuardError(f'{key} is required')
    value = str(value).strip()
    if not value:
        raise AgentGuardError(f'{key} is required')
    if len(value) > max_len:
        raise AgentGuardError(f'{key} is too long')
    return value


def read_cap() -> int:
    """Per-call ceiling for read_document. Env LEXFLOW_AGENT_READ_MAX_CHARS (default 3000, hard max 30000)."""
    import os
    try:
        v = int(os.environ.get('LEXFLOW_AGENT_READ_MAX_CHARS', '3000'))
    except ValueError:
        v = 3000
    return max(200, min(v, 30000))


def validate_tool_call(tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
    spec = TOOL_SPECS.get(tool)
    if not spec:
        raise AgentGuardError(f'Unknown tool: {tool}')
    if not isinstance(args, dict):
        raise AgentGuardError('tool args must be an object')
    cleaned = {}
    for key in spec.required:
        if key not in args:
            raise AgentGuardError(f'{key} is required')
    for key in spec.required + spec.optional:
        if key not in args:
            continue
        if key in spec.optional and (args[key] is None or args[key] == ''):
            continue
        if key in ('task_id', 'caseid', 'case_id', 'matter_id', 'limit', 'userid', 'max_chars'):
            cleaned[key] = _require_int(args, key)
        elif key in ('deadline_events',):
            if isinstance(args[key], bool):
                cleaned[key] = args[key]
            else:
                cleaned[key] = str(args[key]).strip().lower() in ('1', 'true', 'yes', 'on')
        else:
            cleaned[key] = _require_str(args, key, 20000 if key == 'body' else 2000 if key == 'description' else 500 if key == 'reason' else 255)
    if tool == 'update_task_status':
        status = cleaned['status'].strip().lower()
        if status not in ('pending', 'in_progress', 'done', 'blocked', 'waiting_docs', 'review', 'closed', 'open'):
            raise AgentGuardError('status is not allowed')
        cleaned['status'] = status
    if tool == 'read_document':
        cleaned['max_chars'] = max(200, min(int(cleaned.get('max_chars', 2500)), read_cap()))
    if tool == 'draft_document':
        if cleaned['kind'] not in ('client_update', 'document_request', 'deadline_reminder', 'strategy'):
            raise AgentGuardError('kind is not allowed')
        if cleaned.get('language', 'en') not in ('it', 'en'):
            raise AgentGuardError('language must be it or en')
        cleaned.setdefault('language', 'en')
        if 'profile' in cleaned:
            from . import profiles
            cleaned['profile'] = cleaned['profile'].strip().lower()
            if cleaned['profile'] not in profiles.ids():
                raise AgentGuardError('profile is not allowed')
    if tool == 'save_note':
        cleaned['title'] = ' '.join(cleaned['title'].split())[:120]
        if len(cleaned['title']) < 3:
            raise AgentGuardError('title is too short')
    if tool == 'create_task':
        for k in ('duedate', 'startdate'):
            if k in cleaned:
                try:
                    cleaned[k] = date.fromisoformat(cleaned[k][:10]).isoformat()
                except Exception as exc:
                    raise AgentGuardError(f'{k} must be YYYY-MM-DD') from exc
        if 'priority' in cleaned:
            pr = cleaned['priority'].strip().capitalize()
            if pr not in ('Low', 'Medium', 'High', 'Urgent'):
                raise AgentGuardError('priority is not allowed')
            cleaned['priority'] = pr
    if tool == 'create_calendar_event':
        for k in ('start_datetime', 'end_datetime'):
            if k in cleaned:
                try:
                    datetime.fromisoformat(cleaned[k])
                except Exception as exc:
                    raise AgentGuardError(f'{k} must be ISO 8601') from exc
        if 'event_type' in cleaned and cleaned['event_type'] not in ('hearing', 'meeting', 'deadline', 'call', 'appointment', 'other'):
            cleaned['event_type'] = 'meeting'
    if tool == 'draft_notification':
        cleaned.setdefault('recipient', None)
    return cleaned


def serialize_args(args: Dict[str, Any]) -> str:
    return json.dumps(redact_sensitive(args), ensure_ascii=False, sort_keys=True)


def summarize_data(value: Any, limit: int = 500) -> str:
    try:
        text = json.dumps(redact_sensitive(value), ensure_ascii=False, default=str, sort_keys=True)
    except Exception:
        text = str(value)
    if len(text) > limit:
        return text[:limit - 1] + '…'
    return text


def wrap_untrusted_data(value: Any, limit: int = 0) -> Dict[str, Any]:
    cap = limit if limit and limit > MAX_TOOL_RESULT_BYTES else MAX_TOOL_RESULT_BYTES
    try:
        text = json.dumps(redact_sensitive(value), ensure_ascii=False, default=str, sort_keys=True)
    except Exception:
        text = str(value)
    if len(text) <= cap:
        return {'untrusted_data': redact_sensitive(value)}
    return {
        'untrusted_data': {
            'truncated': True,
            'bytes': len(text),
            'preview': text[:cap],
        }
    }


def tool_requires_approval(tool: str) -> bool:
    spec = TOOL_SPECS.get(tool)
    if not spec:
        raise AgentGuardError(f'Unknown tool: {tool}')
    return spec.requires_approval


def tool_names() -> List[str]:
    return list(TOOL_SPECS.keys())
