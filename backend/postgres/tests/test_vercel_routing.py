"""Public ingress contracts; no database or external provider calls."""
import unittest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from backend.vercel_routing import PublicApiPrefix


class VercelRoutingTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        @app.get('/health/ready')
        def health(request: Request):
            return {'ready': True, 'url': str(request.url_for('health'))}
        @app.post('/items')
        async def create(request: Request):
            return {'body': await request.json(), 'authorization': request.headers.get('authorization')}
        app.add_middleware(PublicApiPrefix)
        self.client = TestClient(app)

    def test_public_prefix_and_generated_urls(self):
        result = self.client.get('/api/health/ready?probe=1')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['url'], 'http://testserver/api/health/ready')

    def test_body_and_authorization_are_preserved(self):
        result = self.client.post('/api/items', json={'title': 'Synthetic'}, headers={'Authorization': 'Bearer synthetic'})
        self.assertEqual(result.json(), {'body': {'title': 'Synthetic'}, 'authorization': 'Bearer synthetic'})

    def test_direct_service_paths_and_unknown_prefixes(self):
        self.assertEqual(self.client.get('/health/ready').status_code, 200)
        self.assertEqual(self.client.get('/apix/health/ready').status_code, 404)

    def test_slash_redirect_preserves_public_prefix(self):
        response = self.client.post('/api/items/', follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers['location'], 'http://testserver/api/items')
