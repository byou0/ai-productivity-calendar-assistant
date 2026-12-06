"""Redact authorization callback queries from Uvicorn's standard access logger."""

import logging


class OAuthCallbackFilter(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            address, method, path, version, status = record.args
            if isinstance(path, str) and path.split('?', 1)[0] in ('/calendar/oauth/callback','/calendar/oauth/start','/api/calendar/oauth/callback','/api/calendar/oauth/start'):
                record.args = (address, method, path.split('?',1)[0], version, status)
        return True


def install():
    logger = logging.getLogger('uvicorn.access')
    if not any(isinstance(item, OAuthCallbackFilter) for item in logger.filters):
        logger.addFilter(OAuthCallbackFilter())
