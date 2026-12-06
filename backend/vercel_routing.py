"""Vercel preserves the public /api prefix; local Uvicorn routes stay unchanged."""


class PublicApiPrefix:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            path = scope['path']
            if path == '/api' or path.startswith('/api/'):
                scope = dict(scope)
                # Keep the original request path for redirects. Starlette removes
                # root_path during route matching, and retains it in url_for.
                root = scope.get('root_path', '').rstrip('/')
                scope['root_path'] = root if root.endswith('/api') else root + '/api'
        await self.app(scope, receive, send)
