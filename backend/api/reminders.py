"""HTTP operations for item-associated reminder instructions."""

from fastapi import APIRouter, HTTPException, Response
from pydantic import ValidationError

from backend.repositories import reminders as reminder_repository
from backend.schemas import ReminderCreate, ReminderRead, ReminderUpdate


router = APIRouter(tags=["reminders"])


@router.get("/items/{item_id}/reminders", response_model=list[ReminderRead])
def list_reminders(item_id: int):
    result = reminder_repository.list_reminders(item_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return result


@router.post("/items/{item_id}/reminders", response_model=ReminderRead, status_code=201)
def create_reminder(item_id: int, reminder: ReminderCreate):
    result = reminder_repository.create_reminder(item_id, reminder)
    if result is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return result


@router.patch("/reminders/{reminder_id}", response_model=ReminderRead)
def update_reminder(reminder_id: int, update: ReminderUpdate):
    try:
        result = reminder_repository.update_reminder(reminder_id, update)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors(include_context=False)) from error
    if result is None:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return result


@router.delete("/reminders/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: int):
    if not reminder_repository.delete_reminder(reminder_id):
        raise HTTPException(status_code=404, detail="Reminder not found")
    return Response(status_code=204)
