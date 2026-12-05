"""Verified Supabase identity. Caller-provided resource IDs never establish ownership."""
from dataclasses import dataclass
from functools import lru_cache
import os
from urllib.parse import urlparse
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


@dataclass(frozen=True)
class CurrentUser:
    id: UUID


bearer = HTTPBearer(auto_error=False)


@lru_cache(maxsize=4)
def signing_keys(issuer):
    return jwt.PyJWKClient(issuer + '/.well-known/jwks.json', timeout=5,
                          cache_jwk_set=True, lifespan=300, cache_keys=False)


def verify_access_token(token):
    base = os.getenv('SUPABASE_URL', '').rstrip('/')
    parsed = urlparse(base)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise HTTPException(503, 'Authentication is not configured.')
    issuer = base + '/auth/v1'
    try:
        if not token or len(token) > 16384:
            raise ValueError()
        header = jwt.get_unverified_header(token)
        if header.get('alg') not in ('ES256', 'RS256') or not isinstance(header.get('kid'), str) or not 0 < len(header['kid']) <= 256:
            raise ValueError()
        key = signing_keys(issuer).get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=['ES256', 'RS256'], issuer=issuer,
            audience=os.getenv('SUPABASE_JWT_AUDIENCE', 'authenticated'), leeway=30,
            options={'require': ['sub', 'exp', 'iat', 'iss', 'aud', 'role']})
        if claims['role'] != 'authenticated':
            raise ValueError()
        return CurrentUser(UUID(claims['sub']))
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, 'Authentication verification is temporarily unavailable.') from None
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(401, 'Invalid or expired access token.', headers={'WWW-Authenticate': 'Bearer'}) from None


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or credentials.scheme.lower() != 'bearer':
        raise HTTPException(401, 'Access token required.', headers={'WWW-Authenticate': 'Bearer'})
    return verify_access_token(credentials.credentials)
