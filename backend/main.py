from contextlib import asynccontextmanager, closing

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from backend.api.screenshot_import import router as screenshot_router, initialize_imports
from backend.database import initialize_database, get_connection
from backend.api.items import router
from backend.api.captures import router as captures_router
from backend.api.reminders import router as reminders_router
from backend.api.chat import router as chat_router
from backend.api.calendar import router as calendar_router
from backend.api.routines import router as routines_router
from backend.api.notifications import router as notifications_router
from backend.services.calendar_errors import CalendarFailure
from fastapi.responses import JSONResponse
from backend.services.calendar_logging import install as install_calendar_log_filter

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize once per application startup, preserving saved rows.
    initialize_database()
    initialize_imports()
    install_calendar_log_filter()
    from backend.services.notification_scheduler import start
    scheduler = start()
    from backend.services.conversation_cleanup import start as start_chat_cleanup
    chat_cleanup = start_chat_cleanup()
    try:
        yield
    finally:
        if chat_cleanup:
            chat_cleanup.shutdown(wait=True)
        if scheduler:
            scheduler.shutdown(wait=True)


app = FastAPI(lifespan=lifespan)
app.include_router(router)
from backend.api.daily_brief import router as daily_brief_router
app.include_router(daily_brief_router())
app.include_router(captures_router)
app.include_router(reminders_router)
app.include_router(chat_router)
app.include_router(calendar_router)
app.include_router(routines_router)
app.include_router(notifications_router)
app.include_router(screenshot_router)


@app.middleware('http')
async def calendar_response_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(('/calendar/', '/notifications', '/settings')):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@app.exception_handler(CalendarFailure)
async def calendar_failure_handler(request, error):
    headers = {'Cache-Control': 'no-store'}
    if error.retry_after is not None:
        headers['Retry-After'] = str(error.retry_after)
    return JSONResponse(status_code=error.status, headers=headers,
                        content={'detail': {'code': error.code, 'message': error.message, 'retryable': error.retryable}})


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return {"message": "Function FastAPI"}




@app.middleware('http')
async def workspace_preferences(request, call_next):
    from backend import preferences
    saved=await run_in_threadpool(preferences.for_local)
    token=preferences.current.set(saved['values'] if saved['revision'] else None)
    try: return await call_next(request)
    finally: preferences.current.reset(token)

from backend.preferences import PreferenceWrite
@app.get('/settings')
def read_settings():
    from backend import preferences
    with closing(get_connection()) as conn:
        return preferences.read(conn)

@app.put('/settings')
def write_settings(body: PreferenceWrite):
    from backend import preferences
    with closing(get_connection()) as conn, conn:
        return preferences.save(conn,body)


# DATABASE_URL selects the owner-scoped PostgreSQL application. SQLite routers
# and their embedded local notification scheduler are not mounted in this mode.
import os
from backend.postgres.database import require_production_database
require_production_database()
if os.getenv('DATABASE_URL', '').strip():
    from backend.postgres.app import create_app
    app = create_app()
