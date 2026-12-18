"""Authenticated PostgreSQL application; unavailable endpoints never fall back to SQLite."""
from contextlib import asynccontextmanager
import os
import logging
from fastapi import FastAPI, APIRouter, Depends, HTTPException, Request, Response, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from psycopg import IntegrityError, OperationalError
from backend.auth import current_user
from backend.api.items import item_timezone
from backend.schemas import ItemCreate, ItemUpdate, ItemRead, ItemSection, ItemType, CaptureCreate, CaptureResult, ClearedPage
from backend.services.records import RecordConflict
from backend.postgres import database, items
from backend.postgres.startup import diagnostic

log = logging.getLogger(__name__)


def create_app(pool=None, verifier=current_user):
    @asynccontextmanager
    async def lifespan(app):
        managed = pool is None
        chat_cleanup = None
        app.state.pool = None
        stage = 'configuration'
        try:
            app.state.pool = pool or database.make_pool()
            if managed:
                stage = 'pool_open'
                app.state.pool.open(wait=True)
                stage = 'runtime_validation'
                database.check_runtime(app.state.pool)
                stage = 'cleanup_initialization'
                from backend.services.conversation_cleanup import start
                chat_cleanup = start(postgres=True)
                log.info('PostgreSQL notification scheduling runs only in the separate backend.notification_worker process.')
            stage = 'serving'
            yield
        except Exception as error:
            if managed:
                code, sqlstate = diagnostic(error, stage)
                log.error('PostgreSQL lifecycle failed: stage=%s code=%s sqlstate=%s', stage, code, sqlstate)
                raise RuntimeError(f'PostgreSQL application failed: stage={stage}, code={code}, sqlstate={sqlstate}. Connection details are not logged.') from None
            raise
        finally:
            if chat_cleanup:
                chat_cleanup.shutdown(wait=True)
            if managed and app.state.pool is not None:
                app.state.pool.close()

    from backend.services.calendar_logging import install
    install()
    app = FastAPI(lifespan=lifespan)
    @app.middleware('http')
    async def private_response(request,call_next):
        response=await call_next(request)
        response.headers.setdefault('Cache-Control','no-store')
        return response
    from psycopg import Error as PostgresError
    from psycopg_pool import PoolTimeout
    @app.exception_handler(PostgresError)
    @app.exception_handler(PoolTimeout)
    async def database_failure(request,error):
        return JSONResponse(status_code=503,headers={'Cache-Control':'no-store'},content={'detail':{'code':'database_unavailable','message':'Persistence is unavailable. Reload saved state before retrying.','retryable':True}})
    from backend.services.calendar_errors import CalendarFailure
    @app.exception_handler(CalendarFailure)
    async def calendar_failure(request,error):
        headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}
        if error.retry_after is not None: headers['Retry-After']=str(error.retry_after)
        return JSONResponse(status_code=error.status,headers=headers,content={'detail':{'code':error.code,'message':error.message,'retryable':error.retryable}})
    app.add_middleware(CORSMiddleware, allow_origins=[value.strip() for value in os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:5173').split(',') if value.strip()],
        allow_credentials=True, allow_methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'], allow_headers=['Authorization','Content-Type','X-Dehaze-Calendar','Idempotency-Key','If-Match'])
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
    @router.get('/items/placement-policy')
    def placement_policy_endpoint(user=Depends(verifier), timezone=Depends(item_timezone)):
        from backend.organization import placement_policy
        return placement_policy(timezone)
    @router.get('/items/cleared', response_model=ClearedPage)
    def cleared(query: str | None = Query(default=None, max_length=200), type: ItemType | None = None,
                limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=5000),
                user=Depends(verifier), pool=Depends(db), timezone=Depends(item_timezone)):
        from backend.postgres.cleared import page
        with database.owned_transaction(pool,user) as conn:
            return checked(page,conn,user,query,type,limit,offset,timezone)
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
    from backend import preferences
    async def preference_context(user=Depends(verifier), pool=Depends(db)):
        saved=await run_in_threadpool(preferences.for_user,pool,user)
        token=preferences.current.set(saved['values'] if saved['revision'] else None)
        try: yield
        finally: preferences.current.reset(token)
    @router.get('/settings')
    def read_settings(user=Depends(verifier),pool=Depends(db)):
        with database.owned_transaction(pool,user) as conn:
            return preferences.read(conn,user)
    @router.put('/settings')
    def write_settings(body: preferences.PreferenceWrite,user=Depends(verifier),pool=Depends(db)):
        with database.owned_transaction(pool,user) as conn:
            return preferences.save(conn,body,user)
    app.include_router(router, dependencies=[Depends(preference_context)])
    from backend.api.daily_brief import router as daily_brief_router
    app.include_router(daily_brief_router(verifier, db), dependencies=[Depends(preference_context)])
    from backend.postgres.chat_routes import router as chat_router
    app.include_router(chat_router(verifier,db), dependencies=[Depends(preference_context)])
    from backend.postgres.scheduling_routes import router as scheduling_router
    app.include_router(scheduling_router(verifier,db), dependencies=[Depends(preference_context)])
    from backend.postgres.calendar_routes import router as calendar_router
    app.include_router(calendar_router(verifier,db))
    from backend.postgres.screenshot_routes import router as screenshot_router
    app.include_router(screenshot_router(verifier,db), dependencies=[Depends(preference_context)])
    from backend.postgres.notification_routes import router as notification_router
    app.include_router(notification_router(verifier,db), dependencies=[Depends(preference_context)])

    @app.get('/health/live')
    def live():
        return {'status':'ok', 'database':'postgresql', 'milestone':'calendar-per-user'}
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
        return JSONResponse(status_code=503, content={'detail': {'code':'repository_not_migrated', 'message':'This endpoint is not supported in PostgreSQL mode. No SQLite fallback was used.'}})
    return app
