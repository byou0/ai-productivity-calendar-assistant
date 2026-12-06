"""Offline OAuth configuration, ticket expiry and safe logging checks."""
import json,logging,os,time,unittest
from unittest.mock import patch
from uuid import uuid4
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from backend.auth import CurrentUser
from backend.postgres import calendar as binding
from backend.postgres.app import create_app
from backend.services.calendar_errors import CalendarFailure
from backend.services.calendar_context import repository
from backend.services.calendar_logging import OAuthCallbackFilter

class CalendarConfigTests(unittest.TestCase):
    def setUp(self):
        self.user=CurrentUser(uuid4())
        self.enterContext(patch.dict(os.environ,{'GOOGLE_TOKEN_ENCRYPTION_KEY':Fernet.generate_key().decode(),'GOOGLE_OAUTH_REDIRECT_URI':'https://backend.example/calendar/oauth/callback','CORS_ALLOWED_ORIGINS':'https://frontend.example','GOOGLE_OAUTH_FRONTEND_RETURN_URL':''}))
    def test_https_configuration_and_restricted_return_origin(self):
        self.assertEqual(binding.settings(self.user).account_id,str(self.user.id))
        for uri in ['http://remote.example/calendar/oauth/callback','https://backend.example/wrong','https://backend.example/calendar/oauth/callback?secret=x']:
            with patch.dict(os.environ,{'GOOGLE_OAUTH_REDIRECT_URI':uri}),self.assertRaises(CalendarFailure):binding.settings(self.user)
        with patch.dict(os.environ,{'GOOGLE_OAUTH_FRONTEND_RETURN_URL':'https://untrusted.example/#calendar'}),self.assertRaises(CalendarFailure):binding.return_url()
    def test_ticket_expiry_kind_and_forgery(self):
        config=binding.settings(self.user);data={'kind':'start','owner':str(self.user.id)}
        expired=config.cipher().encrypt_at_time(json.dumps(data).encode(),int(time.time())-601).decode()
        for ticket,kind in [(expired,'start'),('forged','start'),(binding.seal(config,data),'callback')]:
            with self.assertRaises(CalendarFailure):binding.unseal(config,ticket,kind)
    def test_postgres_unscoped_calendar_never_uses_sqlite(self):
        with patch.dict(os.environ,{'DATABASE_URL':'postgresql://runtime:synthetic@localhost/db'}),patch('backend.database.get_connection',side_effect=AssertionError('SQLite fallback')):
            with self.assertRaises(CalendarFailure) as error:repository.account('local-dev')
            self.assertEqual(error.exception.code,'calendar_scope_required')
    def test_callback_and_ticket_queries_are_redacted(self):
        for path in ['/calendar/oauth/callback?code=synthetic','/calendar/oauth/start?ticket=synthetic']:
            record=logging.LogRecord('uvicorn.access',20,'',0,'',('address','GET',path,'1.1',200),None)
            OAuthCallbackFilter().filter(record);self.assertEqual(record.args[2],path.split('?')[0])
    def test_cors_supports_calendar_headers_and_credentials(self):
        with TestClient(create_app(pool=object(),verifier=lambda:self.user)) as client:
            response=client.options('/calendar/accounts/'+str(self.user.id)+'/events',headers={'Origin':'https://frontend.example','Access-Control-Request-Method':'PATCH','Access-Control-Request-Headers':'authorization,x-dehaze-calendar,idempotency-key,if-match'})
        self.assertEqual(response.status_code,200);self.assertEqual(response.headers['access-control-allow-credentials'],'true')
