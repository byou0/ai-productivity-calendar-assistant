"""Routine and task recurrence endpoints, separate from notification scheduling."""
from contextlib import closing
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Response

from backend.database import get_connection
from backend.recurrence_schemas import RoutineCreate, RoutineUpdate, TaskSchedule, OccurrenceAction, OccurrenceReopen, MarkEdit
from backend.repositories import routines
from backend.services.records import RecordConflict, RecordNotFound, DueConflict
from backend.schemas import CompletedOccurrencePage

router = APIRouter(tags=['routines'])


def call(function, *args):
    try:
        return function(*args)
    except RecordNotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except DueConflict as exc:
        raise HTTPException(409, {'code': 'due_conflict', 'message': str(exc)}) from None
    except RecordConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post('/routines', status_code=201)
def create_routine(data: RoutineCreate):
    return call(routines.create, data)


@router.get('/routines')
def list_routines():
    with closing(get_connection()) as conn:
        return [routines.describe(conn, 'routine', row['id']) for row in conn.execute('SELECT id FROM routines ORDER BY created_at DESC,id DESC')]


@router.get('/routines/{routine_id}')
def get_routine(routine_id: int):
    with closing(get_connection()) as conn:
        return call(routines.describe, conn, 'routine', routine_id)


@router.patch('/routines/{routine_id}')
def update_routine(routine_id: int, data: RoutineUpdate):
    return call(routines.update, 'routine', routine_id, data)


@router.delete('/routines/{routine_id}', status_code=204)
def delete_routine(routine_id: int, expected_revision: str = Query(min_length=1)):
    with closing(get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        row = call(routines.parent, conn, 'routine', routine_id)
        if row['revision'] != expected_revision:
            raise HTTPException(409, 'This routine changed. Reload before deleting.')
        conn.execute('DELETE FROM routines WHERE id=?', (routine_id,))
    return Response(status_code=204)


@router.get('/items/{item_id}/recurrence')
def get_task_recurrence(item_id: int):
    with closing(get_connection()) as conn:
        return call(routines.describe, conn, 'task', item_id)


@router.put('/items/{item_id}/recurrence')
def set_task_recurrence(item_id: int, data: TaskSchedule):
    return call(routines.update, 'task', item_id, data)


def read_history(kind, ident, start, end):
    if end < start or (end - start).days > 366:
        raise HTTPException(422, 'History range must be ordered and at most 366 days.')
    with closing(get_connection()) as conn:
        return call(routines.history, conn, kind, ident, start, end)


@router.get('/routines/{routine_id}/history')
def routine_history(routine_id: int, start: date, end: date):
    return read_history('routine', routine_id, start, end)


@router.get('/items/{item_id}/recurrence/history')
def task_history(item_id: int, start: date, end: date):
    return read_history('task', item_id, start, end)


@router.get('/items/{item_id}/recurrence/completions', response_model=CompletedOccurrencePage)
def completed_task_history(item_id: int, limit: int = Query(default=20, ge=1, le=100),
                           offset: int = Query(default=0, ge=0, le=5000)):
    from backend.repositories.cleared import completed_history
    return call(completed_history, item_id, limit, offset)


@router.post('/routines/{routine_id}/occurrences')
def mark_routine(routine_id: int, data: OccurrenceAction):
    return call(routines.mark, 'routine', routine_id, data)


@router.post('/items/{item_id}/recurrence/occurrences')
def mark_task(item_id: int, data: OccurrenceAction):
    return call(routines.mark, 'task', item_id, data)


@router.patch('/routines/{routine_id}/marks/{mark_id}')
def edit_mark(routine_id: int, mark_id: str, data: MarkEdit):
    return call(routines.edit_mark, routine_id, mark_id, data.expected_marked_at, data.marked_at)


@router.post('/items/{item_id}/recurrence/marks/{mark_id}/reopen')
def reopen_task_occurrence(item_id: int, mark_id: str, data: OccurrenceReopen):
    return call(routines.reopen_task, item_id, mark_id, data)


@router.delete('/routines/{routine_id}/marks/{mark_id}', status_code=204)
def delete_mark(routine_id: int, mark_id: str, expected_marked_at: str):
    call(routines.edit_mark, routine_id, mark_id, expected_marked_at)
    return Response(status_code=204)
