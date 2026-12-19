"""Validated preferences. No preference grants action authority."""
from contextvars import ContextVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

current = ContextVar('workspace_preferences', default=None)

class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    appearance: Literal['light','dark','system','editorial','precision','ambient'] = 'light'
    motion: Literal['system','reduce'] = 'system'
    default_placement: Literal['automatic','in_focus','on_horizon','inbox'] = 'automatic'
    upcoming_window_days: int = Field(default=7, ge=1, le=21)
    task_sort: Literal['default','deadline','priority'] = 'default'
    organization_timezone: str | None = Field(default=None, max_length=80)
    response_style: Literal['balanced','concise','detailed'] = 'balanced'
    daily_brief_ai_enabled: bool = False
    assistant_tone: Literal['calm','direct','supportive'] = 'calm'
    reminder_offset_minutes: int = Field(default=0, ge=0, le=10080)
    reminder_date_hour: int = Field(default=9, ge=0, le=23)
    event_duration_minutes: int = Field(default=60, ge=5, le=480, multiple_of=5)
    @field_validator('organization_timezone')
    @classmethod
    def zone(cls, value):
        if value:
            try: ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError): raise ValueError('Choose an IANA timezone.') from None
        return value or None

class PreferenceWrite(Preferences):
    expected_revision: int = Field(ge=0)

def defaults(): return Preferences().model_dump()

def read(conn, user=None):
    if user is not None:
        row = conn.execute('SELECT settings,revision FROM app.user_preferences WHERE owner_id=%s', (user.id,)).fetchone()
        return {'values':{**defaults(),**row['settings']},'revision':row['revision']} if row else {'values':defaults(), 'revision':0}
    import json
    row=conn.execute('SELECT value,revision FROM user_preferences WHERE id=1').fetchone()
    return {'values':{**defaults(),**json.loads(row['value'])}, 'revision':row['revision']} if row else {'values':defaults(),'revision':0}

def save(conn, body, user=None):
    from fastapi import HTTPException
    from psycopg.types.json import Jsonb
    import json
    values=body.model_dump(exclude={'expected_revision'})
    expected=body.expected_revision
    if user is not None:
        conn.execute('INSERT INTO app.user_preferences(owner_id) VALUES(%s) ON CONFLICT DO NOTHING', (user.id,))
        row=conn.execute('UPDATE app.user_preferences SET settings=%s,revision=revision+1 WHERE owner_id=%s AND revision=%s RETURNING revision', (Jsonb(values),user.id,expected)).fetchone()
    else:
        conn.execute("INSERT OR IGNORE INTO user_preferences(id,value,revision) VALUES(1,'{}',0)")
        row=conn.execute('UPDATE user_preferences SET value=?,revision=revision+1 WHERE id=1 AND revision=? RETURNING revision',(json.dumps(values),expected)).fetchone()
    if not row: raise HTTPException(409,'Settings changed on another device. Reload settings before saving; your draft is kept.')
    return {'values':values,'revision':row['revision']}

def for_user(pool,user):
    from backend.postgres.database import owned_transaction
    with owned_transaction(pool,user) as conn:
        return read(conn,user)

def for_local():
    from contextlib import closing
    from backend.database import get_connection
    with closing(get_connection()) as conn:
        return read(conn)
