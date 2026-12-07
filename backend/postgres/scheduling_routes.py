"""Existing scheduling HTTP contracts using verified owners and PostgreSQL only."""
from datetime import date
from fastapi import APIRouter,Depends,Query,Response,HTTPException
from psycopg import Error as DatabaseError
from psycopg_pool import PoolTimeout
from pydantic import ValidationError
from backend.postgres.database import owned_transaction
from backend.postgres import scheduling,reminders
from backend.recurrence_schemas import RoutineCreate,RoutineUpdate,TaskSchedule,OccurrenceAction,OccurrenceReopen,MarkEdit
from backend.schemas import ScheduledReminderCreate,ReminderUpdate,ReminderRead,CompletedOccurrencePage
from backend.services.records import RecordConflict,DueConflict


def router(verifier,database):
    routes=APIRouter(tags=['scheduling'])
    def session(user=Depends(verifier),pool=Depends(database)): return pool,user
    def run(session,call,*args):
        pool,user=session
        try:
            with owned_transaction(pool,user) as conn: return call(conn,user,*args)
        except DueConflict as exc: raise HTTPException(409,{'code':'due_conflict','message':str(exc)}) from None
        except RecordConflict as exc: raise HTTPException(409,str(exc)) from None
        except ValidationError as exc: raise HTTPException(422,exc.errors(include_input=False,include_context=False)) from None
        except (DatabaseError,PoolTimeout): raise HTTPException(503,'Scheduling persistence is unavailable. Reload saved state before retrying.') from None
    @routes.post('/routines',status_code=201)
    def create(data:RoutineCreate,session=Depends(session)): return run(session,scheduling.create,data)
    @routes.get('/routines')
    def listing(session=Depends(session)):
        def fetch(conn,user):
            return [scheduling.describe(conn,user,'routine',row['id']) for row in conn.execute('SELECT id FROM app.routines WHERE owner_id=%s ORDER BY created_at DESC,id DESC',(user.id,)).fetchall()]
        return run(session,fetch)
    @routes.get('/routines/{ident}')
    def get(ident:int,session=Depends(session)): return run(session,scheduling.describe,'routine',ident)
    @routes.patch('/routines/{ident}')
    def update(ident:int,data:RoutineUpdate,session=Depends(session)): return run(session,scheduling.update,'routine',ident,data)
    @routes.delete('/routines/{ident}',status_code=204)
    def delete(ident:int,expected_revision:str=Query(min_length=1),session=Depends(session)):
        def remove(conn,user):
            row=scheduling.parent(conn,user,'routine',ident,True)
            if row['revision']!=expected_revision: raise RecordConflict('This routine changed. Reload before deleting.')
            conn.execute('DELETE FROM app.routines WHERE owner_id=%s AND id=%s',(user.id,ident))
        run(session,remove);return Response(status_code=204)
    @routes.get('/items/{ident}/recurrence')
    def recurrence(ident:int,session=Depends(session)): return run(session,scheduling.describe,'task',ident)
    @routes.put('/items/{ident}/recurrence')
    def set_recurrence(ident:int,data:TaskSchedule,session=Depends(session)): return run(session,scheduling.update,'task',ident,data)
    @routes.get('/routines/{ident}/history')
    def routine_history(ident:int,start:date,end:date,session=Depends(session)): return run(session,scheduling.history,'routine',ident,start,end)
    @routes.get('/items/{ident}/recurrence/history')
    def task_history(ident:int,start:date,end:date,session=Depends(session)): return run(session,scheduling.history,'task',ident,start,end)
    @routes.get('/items/{ident}/recurrence/completions',response_model=CompletedOccurrencePage)
    def completions(ident:int,limit:int=Query(default=20,ge=1,le=100),offset:int=Query(default=0,ge=0,le=5000),session=Depends(session)):
        from backend.postgres.cleared import completed_history
        return run(session,completed_history,ident,limit,offset)
    @routes.post('/routines/{ident}/occurrences')
    def mark_routine(ident:int,data:OccurrenceAction,session=Depends(session)): return run(session,scheduling.mark,'routine',ident,data)
    @routes.post('/items/{ident}/recurrence/occurrences')
    def mark_task(ident:int,data:OccurrenceAction,session=Depends(session)): return run(session,scheduling.mark,'task',ident,data)
    @routes.post('/items/{ident}/recurrence/marks/{mark_id}/reopen')
    def reopen_task(ident:int,mark_id:str,data:OccurrenceReopen,session=Depends(session)): return run(session,scheduling.reopen_task,ident,mark_id,data)
    @routes.patch('/routines/{ident}/marks/{mark_id}')
    def edit(ident:int,mark_id:str,data:MarkEdit,session=Depends(session)): return run(session,scheduling.edit_mark,ident,mark_id,data.expected_marked_at,data.marked_at)
    @routes.delete('/routines/{ident}/marks/{mark_id}',status_code=204)
    def remove_mark(ident:int,mark_id:str,expected_marked_at:str,session=Depends(session)):
        run(session,scheduling.edit_mark,ident,mark_id,expected_marked_at);return Response(status_code=204)
    @routes.get('/items/{ident}/reminders',response_model=list[ReminderRead])
    def list_reminders(ident:int,session=Depends(session)):return run(session,reminders.listing,ident)
    @routes.get('/reminders/{ident}',response_model=ReminderRead)
    def get_reminder(ident:int,session=Depends(session)):
        from backend.postgres.items import wire
        return run(session,lambda conn,user:wire(reminders.get(conn,user,ident)))
    @routes.post('/items/{ident}/reminders',response_model=ReminderRead,status_code=201)
    def create_reminder(ident:int,data:ScheduledReminderCreate,session=Depends(session)):return run(session,reminders.create,ident,data)
    @routes.patch('/reminders/{ident}',response_model=ReminderRead)
    def update_reminder(ident:int,data:ReminderUpdate,session=Depends(session)):return run(session,reminders.update,ident,data)
    @routes.delete('/reminders/{ident}',status_code=204)
    def delete_reminder(ident:int,expected_revision:str|None=None,session=Depends(session)):
        run(session,reminders.delete,ident,expected_revision);return Response(status_code=204)
    return routes
