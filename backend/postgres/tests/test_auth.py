from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.auth import verify_access_token
from backend.postgres.app import create_app

ISSUER = 'https://synthetic.supabase.co/auth/v1'


def token(key, subject=None, **changes):
    now = datetime.now(timezone.utc)
    claims = {'sub': str(subject or uuid4()), 'iss': ISSUER, 'aud': 'authenticated', 'role': 'authenticated',
              'iat': now, 'exp': now + timedelta(minutes=10), **changes}
    return jwt.encode(claims, key, algorithm='RS256', headers={'kid': 'synthetic-key'})


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'SUPABASE_URL': 'https://synthetic.supabase.co'}))
        self.keys = self.enterContext(patch('backend.auth.signing_keys'))
        self.keys.return_value.get_signing_key_from_jwt.return_value = SimpleNamespace(key=self.key.public_key())

    def test_verified_subject_only(self):
        subject = uuid4()
        self.assertEqual(verify_access_token(token(self.key, subject, user_id=str(uuid4()))).id, subject)

    def test_invalid_claims_and_signatures_fail_closed(self):
        changes = [{'iss':'https://other.invalid/auth/v1'}, {'aud':'other'}, {'role':'service_role'},
            {'sub':'not-a-uuid'}, {'exp':datetime.now(timezone.utc)-timedelta(minutes=5)},
            {'iat':datetime.now(timezone.utc)+timedelta(minutes=5)}]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(HTTPException) as failure:
                verify_access_token(token(self.key, **change))
            self.assertEqual(failure.exception.status_code, 401)
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with self.assertRaises(HTTPException) as failure:
            verify_access_token(token(other))
        self.assertEqual(failure.exception.status_code, 401)

    def test_missing_required_claim(self):
        claims = jwt.decode(token(self.key), options={'verify_signature': False})
        del claims['exp']
        with self.assertRaises(HTTPException):
            verify_access_token(jwt.encode(claims, self.key, algorithm='RS256', headers={'kid':'synthetic-key'}))

    def test_symmetric_algorithm_and_untrusted_jku_not_used(self):
        with self.assertRaises(HTTPException):
            verify_access_token(jwt.encode({'sub':str(uuid4())}, 'synthetic-secret-at-least-32-bytes', algorithm='HS256', headers={'kid':'x','jku':'https://attacker.invalid'}))
        self.keys.assert_not_called()

    def test_routes_require_bearer_before_database_access(self):
        with TestClient(create_app(pool=object())) as client:
            for method, path, body in [('GET','/items',None), ('GET','/settings',None), ('PUT','/settings',{'expected_revision':0}), ('POST','/items',{'title':'Private'}),
                ('PATCH','/items/1',{'title':'Changed'}), ('DELETE','/items/1',None),
                ('POST','/captures',{'text':'Private'}), ('GET','/captures/1',None), ('POST','/chat/conversations',{})]:
                response = client.request(method, path, json=body)
                self.assertEqual(response.status_code, 401, response.text)
            response = client.get('/items', headers={'Authorization':'Bearer malformed'})
            self.assertEqual(response.status_code, 401)

    def test_unmigrated_routes_never_use_legacy_database(self):
        with TestClient(create_app(pool=object())) as client, patch('backend.database.get_connection', side_effect=AssertionError('SQLite fallback')):
            response = client.get('/calendar/status', headers={'Authorization':'Bearer '+token(self.key)})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['detail']['code'], 'repository_not_migrated')

    def test_verification_outage_is_not_authenticated(self):
        self.keys.return_value.get_signing_key_from_jwt.side_effect = jwt.PyJWKClientConnectionError('synthetic outage')
        with self.assertRaises(HTTPException) as failure:
            verify_access_token(token(self.key))
        self.assertEqual(failure.exception.status_code, 503)

    def test_missing_configuration_fails_closed(self):
        with patch.dict(os.environ, {'SUPABASE_URL':''}), self.assertRaises(HTTPException) as failure:
            verify_access_token(token(self.key))
        self.assertEqual(failure.exception.status_code, 503)

    def test_chat_pool_exhaustion_is_a_recoverable_service_error(self):
        from backend.auth import CurrentUser
        from psycopg_pool import PoolTimeout
        from backend.postgres.chat import Chat
        app = create_app(pool=object(),verifier=lambda:CurrentUser(uuid4()))
        with patch('backend.preferences.for_user',return_value={'values':{},'revision':0}),patch.object(Chat,'submit',side_effect=PoolTimeout('synthetic outage')),TestClient(app) as client:
            response = client.post('/chat/conversations/'+str(uuid4())+'/messages',json={
                'client_message_id':str(uuid4()),'text':'Synthetic message','timezone':'UTC'})
        self.assertEqual(response.status_code,503)
        self.assertNotIn('synthetic outage',response.text)

    def test_scheduling_undo_conflict_returns_409(self):
        from backend.auth import CurrentUser
        from backend.postgres.actions import Actions
        from backend.services.records import RecordConflict
        app=create_app(pool=object(),verifier=lambda:CurrentUser(uuid4()))
        with patch('backend.preferences.for_user',return_value={'values':{},'revision':0}),patch.object(Actions,'undo',side_effect=RecordConflict('The schedule changed.')),TestClient(app) as client:
            result=client.post('/chat/conversations/'+str(uuid4())+'/actions/'+str(uuid4())+'/undo',json={'request_id':str(uuid4())})
        self.assertEqual(result.status_code,409)
