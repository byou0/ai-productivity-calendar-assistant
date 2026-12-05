"""Phase-one application: unported endpoints never fall back to shared SQLite."""
from contextlib import asynccontextmanager
import os
from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, Response, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from psycopg import IntegrityError, OperationalError
from backend.auth import current_user
from backend.api.items import item_timezone
from backend.schemas import ItemCreate, ItemUpdate, ItemRead, ItemSection, ItemType, CaptureCreate, CaptureResult, ClearedPage
from backend.services.records import RecordConflict
from backend.postgres import database, items


def create_app(pool=None, verifier=current_user):
    @asynccontextmanager
    async def lifespan(app):
        managed = pool is None
        app.state.pool = pool or database.make_pool()
        try:
            if managed:
                app.state.pool.open(wait=True)
                database.check_runtime(app.state.pool)
            yield
        except Exception:
            if managed:
                raise RuntimeError('PostgreSQL application failed; verify migrations, runtime privileges and configuration. Connection details are not logged.') from None
            raise
        finally:
            if managed:
                app.state.pool.close()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[value.strip() for value in os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:5173').split(',') if value.strip()],
        allow_methods=['GET','POST','PATCH','DELETE','OPTIONS'], allow_headers=['Authorization','Content-Type'])
    router = APIRouter()
    def db(request: Request):
        return request.app.state.pool
    def checked(call, *args):
        try:
            return call(*args)
        except RecordConflict as error:
            raise HTTPException(409, str(error)) from None
        except ValidationError as error:
            raise HTTPException(422, error.errors(include_context=False, include_input=False)) from None
        except IntegrityError:
            raise HTTPException(409, 'The requested relationship or item state is not valid.') from None
        except OperationalError:
            raise HTTPException(503, 'The database is temporarily unavailable.') from None

    @router.post('/items', response_model=ItemRead, status_code=201)
    def create(body: ItemCreate, user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        return checked(items.create, pool, user, body, timezone)
    @router.get('/items', response_model=list[ItemRead])
    def listing(section: ItemSection | None = None, type: ItemType | None = None, archived: bool = False,
                user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        return checked(items.listing, pool, user, section, type, archived, timezone)
    @router.get('/items/cleared', response_model=ClearedPage)
    def cleared(query: str | None = Query(default=None, max_length=200), type: ItemType | None = None,
                limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=5000),
                user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        rows = checked(items.listing, pool, user, 'cleared', type, False, timezone)
        if query:
            rows = [row for row in rows if query.casefold() in (row['title'] + ' ' + (row['description'] or '')).casefold()]
        return {'records': rows[offset:offset+limit], 'has_more': len(rows)>offset+limit, 'limit':limit, 'offset':offset}
    @router.get('/items/{ident}', response_model=ItemRead)
    def get(ident: int, user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        return checked(items.retrieve, pool, user, ident, timezone)
    @router.patch('/items/{ident}', response_model=ItemRead)
    def update(ident: int, body: ItemUpdate, user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        return checked(items.update, pool, user, ident, body, timezone)
    @router.delete('/items/{ident}', status_code=204)
    def delete(ident: int, expected_revision: str | None = None, user=Depends(verifier), pool=Depends(db)):
        checked(items.delete, pool, user, ident, expected_revision)
        return Response(status_code=204)
    @router.post('/captures', response_model=CaptureResult, status_code=201)
    def capture(body: CaptureCreate, user=Depends(verifier), pool=Depends(db)):
        return checked(items.create_capture, pool, user, body)
    @router.get('/captures/{ident}', response_model=CaptureResult)
    def capture_detail(ident: int, user=Depends(verifier), pool=Depends(db)):
        return checked(items.get_capture, pool, user, ident)
    app.include_router(router)
    from backend.postgres.chat_routes import router as chat_router
    app.include_router(chat_router(verifier,db))

    @app.get('/health/live')
    def live():
        return {'status':'ok', 'database':'postgresql', 'milestone':'items-captures'}
    @app.get('/health/ready')
    def ready(pool=Depends(db)):
        try:
            with pool.connection() as conn:
                conn.execute('SELECT 1')
        except Exception:
            raise HTTPException(503, 'Database unavailable.') from None
        return {'status':'ready'}
    @app.api_route('/{path:path}', methods=['GET','POST','PUT','PATCH','DELETE'], include_in_schema=False)
    def not_migrated(path: str, user=Depends(verifier)):
        return JSONResponse(status_code=503, content={'detail': {'code':'repository_not_migrated', 'message':'This endpoint is not available in the PostgreSQL milestone. No SQLite fallback was used.'}})
    return app
