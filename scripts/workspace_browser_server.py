"""Disposable local browser acceptance server. Real SQLite APIs; mocked paid providers.

Run from repository root with backend/.venv/Scripts/python.exe scripts/workspace_browser_server.py.
Never imports root .env, never connects to hosted databases, binds loopback only.
"""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

def reply(history, timezone, received_at, execute):
    text = next((row['content'] for row in reversed(history) if row['role'] == 'user'), '')
    if 'Save acceptance task' in text and not execute.has_planned():
        execute(SimpleNamespace(name='create_item', call_id='acceptance-create', arguments=json.dumps({
            'action_key':'acceptance-create', 'scope':'broad', 'assumptions':[],
            'section_origin':'explicit', 'item':{'title':'Acceptance saved task', 'type':'task', 'section':'in_focus'}})))
        execute.finalize()
        return 'Review the proposed task before saving.'
    return 'Mocked AI reply. This conversation uses the real local API and persistence.'

if __name__ == '__main__':
    with TemporaryDirectory(prefix='dehaze-workspace-acceptance-') as folder, patch('dotenv.load_dotenv'):
        os.environ.update(DATABASE_URL='', APP_ENV='development', SQLITE_DATABASE_PATH=str(Path(folder)/'workspace.sqlite3'),
            NOTIFICATIONS_SCHEDULER_ENABLED='0', CHAT_TEMP_CLEANUP_ENABLED='0', AI_USAGE_LOG='0', OPENAI_API_KEY='mocked-local-only')
        from backend.main import app
        from backend.services.daily_brief import Selection
        @app.get('/__workspace_acceptance__', include_in_schema=False)
        def acceptance_mode():
            return {'mode':'disposable-sqlite-with-mocked-providers'}

        from backend import database
        from backend.repositories import items
        from backend.schemas import ItemCreate
        database.initialize_database()
        items.create_item(ItemCreate(title='Acceptance focus task', type='task', section='in_focus', section_mode='manual'))
        items.create_item(ItemCreate(title='Acceptance horizon task', type='task', section='on_horizon', section_mode='manual'))
        suggestion = dict(kind='note', title='Acceptance screenshot note', description='A source-backed thought',
            location=None, due_date=None, due_time=None, start_date=None, start_time=None, end_date=None,
            end_time=None, all_day=False, timezone=None, source_text='Acceptance screenshot note', warnings=[])
        with patch('backend.services.daily_brief.model_select', side_effect=lambda rows: Selection(items=[{'key':row['key'],'reason':row['reasons'][0]} for row in rows[:3]])), patch('backend.services.chat.generate_reply', side_effect=reply), patch('backend.api.screenshot_import.OpenAI') as vision:
            vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(
                status='completed', output_text=json.dumps({'suggestions':[suggestion], 'warnings':[]}))
            import uvicorn
            uvicorn.run(app, host='127.0.0.1', port=8000, log_level='warning', access_log=False)
