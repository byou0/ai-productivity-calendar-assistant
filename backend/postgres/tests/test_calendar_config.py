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

    def test_hosted_client_json_uses_existing_web_client_validation_without_files(self):
        from backend.services import calendar_auth
        client={'web': {'auth_uri':'https://accounts.google.com/o/oauth2/auth',
            'token_uri':'https://oauth2.googleapis.com/token',
            'redirect_uris':['https://backend.example/calendar/oauth/callback'],
            'client_id':'synthetic','client_secret':'synthetic'}}
        with patch.dict(os.environ,{'GOOGLE_OAUTH_CLIENT_JSON':json.dumps(client)}), \
             patch('pathlib.Path.read_text',side_effect=AssertionError('No secret files')), \
             patch.object(calendar_auth.Flow,'from_client_config') as flow:
            calendar_auth.make_flow(binding.settings(self.user),'synthetic-verifier')
            self.assertEqual(flow.call_args.args[0],client)
            self.assertEqual(flow.call_args.kwargs['redirect_uri'],'https://backend.example/calendar/oauth/callback')
        for value in ['not-json', json.dumps({'web':{'redirect_uris':[]}})]:
            with patch.dict(os.environ,{'GOOGLE_OAUTH_CLIENT_JSON':value}), self.assertRaises(CalendarFailure) as caught:
                calendar_auth.make_flow(binding.settings(self.user),'synthetic')
            self.assertEqual(caught.exception.code,'calendar_not_configured')
    def test_postgres_unscoped_calendar_never_uses_sqlite(self):
        with patch.dict(os.environ,{'DATABASE_URL':'postgresql://runtime:synthetic@localhost/db'}),patch('backend.database.get_connection',side_effect=AssertionError('SQLite fallback')):
            with self.assertRaises(CalendarFailure) as error:repository.account('local-dev')
            self.assertEqual(error.exception.code,'calendar_scope_required')
    def test_callback_and_ticket_queries_are_redacted(self):
        for path in ['/calendar/oauth/callback?code=synthetic','/calendar/oauth/start?ticket=synthetic','/api/calendar/oauth/callback?code=synthetic','/api/calendar/oauth/start?ticket=synthetic']:
            record=logging.LogRecord('uvicorn.access',20,'',0,'',('address','GET',path,'1.1',200),None)
            OAuthCallbackFilter().filter(record);self.assertEqual(record.args[2],path.split('?')[0])
    def test_cors_supports_calendar_headers_and_credentials(self):
        with TestClient(create_app(pool=object(),verifier=lambda:self.user)) as client:
            response=client.options('/calendar/accounts/'+str(self.user.id)+'/events',headers={'Origin':'https://frontend.example','Access-Control-Request-Method':'PATCH','Access-Control-Request-Headers':'authorization,x-dehaze-calendar,idempotency-key,if-match'})
        self.assertEqual(response.status_code,200);self.assertEqual(response.headers['access-control-allow-credentials'],'true')

    def test_public_api_prefix_oauth_handshake_and_callback_cookie(self):
        from urllib.parse import urlparse,parse_qs
        from backend.vercel_routing import PublicApiPrefix
        for prefix in ('','/api'):
            with self.subTest(prefix=prefix),patch.dict(os.environ,{'GOOGLE_OAUTH_REDIRECT_URI':f'https://backend.example{prefix}/calendar/oauth/callback'}):
                app=create_app(pool=object(),verifier=lambda:self.user)
                app.add_middleware(PublicApiPrefix)
                with TestClient(app,base_url='https://backend.example') as client, \
                     patch('backend.services.calendar_auth.connect',return_value=('https://accounts.google.com/o/oauth2/auth?state=synthetic','c'*40)), \
                     patch('backend.postgres.calendar_routes.CalendarRepository') as repo, \
                     patch('backend.services.calendar_auth.callback',return_value={'connected':True}) as callback:
                    repo.return_value.consume_oauth.return_value={'id':'synthetic'}
                    started=client.post(f'{prefix}/calendar/accounts/{self.user.id}/connect',headers={'Origin':'https://frontend.example','X-Dehaze-Calendar':'1'})
                    self.assertEqual(started.status_code,200,started.text)
                    url=started.json()['authorization_url']
                    self.assertEqual(urlparse(url).path,f'{prefix}/calendar/oauth/start')
                    ticket=parse_qs(urlparse(url).query)['ticket'][0]
                    page=client.get(url)
                    self.assertEqual(page.status_code,200)
                    self.assertIn(f'fetch("{prefix}/calendar/oauth/start"',page.text)
                    browser=client.post(f'{prefix}/calendar/oauth/start',json={'ticket':ticket,'browser_challenge':'c'*40},headers={'Origin':'https://backend.example'})
                    self.assertEqual(browser.status_code,200,browser.text)
                    cookie=browser.headers['set-cookie']
                    self.assertIn(f'Path={prefix}/calendar/oauth/callback',cookie)
                    self.assertIn('HttpOnly',cookie);self.assertIn('Secure',cookie);self.assertIn('SameSite=lax',cookie)
                    result=client.get(f'{prefix}/calendar/oauth/callback?state=synthetic&code=synthetic')
                    self.assertEqual(result.status_code,200,result.text)
                    self.assertEqual(result.json(),{'connected':True,'local_development_only':False})
                    callback.assert_called_once_with('synthetic','c'*40,'synthetic',None)
                    self.assertIn(f'Path={prefix}/calendar/oauth/callback',result.headers['set-cookie'])
