import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from backend import database
from backend.api import screenshot_import as module

class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DATABASE_PATH', Path(self.temp.name) / 'test.sqlite3')
        self.db.start()
        database.initialize_database()
        module.initialize_imports()
        app = FastAPI()
        app.include_router(module.router)
        self.client = TestClient(app)
        image = io.BytesIO()
        Image.new('RGB', (20, 20), 'white').save(image, format='PNG')
        self.image = base64.b64encode(image.getvalue()).decode()
    def tearDown(self):
        self.client.close(); self.db.stop(); self.temp.cleanup()
    def count(self):
        with __import__('contextlib').closing(database.get_connection()) as conn:
            return conn.execute('SELECT count(*) FROM items').fetchone()[0]
    def extract(self, response):
        fake = MagicMock()
        fake.return_value.__enter__.return_value.responses.create.return_value = response
        with patch.object(module, 'OpenAI', fake), patch.object(module, 'load_dotenv'), patch.dict(os.environ, {'OPENAI_API_KEY': 'synthetic-test-key'}):
            result = self.client.post('/screenshot-import/extract', json={'image_base64': self.image})
        return result, fake
    def test_extract_draft_only(self):
        suggestion = dict(kind='task', title='Synthetic lab', description=None, location=None, due_date='2026-12-04', due_time=None, start_date=None, start_time=None, end_date=None, end_time=None, all_day=False, timezone=None, source_text='Lab due December 4, 2026', warnings=[])
        result, fake = self.extract(SimpleNamespace(status='completed', output_text=json.dumps({'suggestions':[suggestion], 'warnings':[]})))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.count(), 0)
        args = fake.return_value.__enter__.return_value.responses.create.call_args.kwargs
        self.assertFalse(args['store'])
        self.assertTrue(args['text']['format']['strict'])
    def test_bad_image_never_calls_provider(self):
        with patch.object(module, 'OpenAI') as fake:
            result = self.client.post('/screenshot-import/extract', json={'image_base64': 'not image'})
            self.assertEqual(result.status_code, 400); fake.assert_not_called()
    def test_incomplete_and_invalid_response(self):
        for response, code in [(SimpleNamespace(status='incomplete', output_text=''),502),(SimpleNamespace(status='completed', output_text=''),422),(SimpleNamespace(status='completed', output_text='bad json'),502)]:
            result, _ = self.extract(response)
            self.assertEqual(result.status_code, code)
            self.assertEqual(self.count(), 0)
    def test_retry_is_idempotent_and_conflict_rejected(self):
        body = {'request_id': str(uuid4()), 'item': {'title':'Synthetic lab', 'type':'task','due_date':'2026-12-04'}}
        first = self.client.post('/screenshot-import/tasks?timezone=America/New_York',json=body)
        self.assertEqual(first.status_code,200,first.text)
        second = self.client.post('/screenshot-import/tasks?timezone=America/New_York',json=body)
        self.assertEqual(first.json(),second.json()); self.assertEqual(self.count(),1)
        body['item']['title']='Different'
        self.assertEqual(self.client.post('/screenshot-import/tasks?timezone=America/New_York',json=body).status_code,409)
        self.assertEqual(self.count(),1)
    def test_invalid_task_not_saved(self):
        for item in [{'title':'Note','type':'note'}, {'title':'Bad date','type':'task','due_date':'2026-02-30'}]:
            response=self.client.post('/screenshot-import/tasks',json={'request_id':str(uuid4()),'item':item})
            self.assertEqual(response.status_code,422)
        self.assertEqual(self.count(),0)

if __name__ == '__main__': unittest.main()

