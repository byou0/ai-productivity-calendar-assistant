"""HTTP operations for item-associated reminder instructions."""

from fastapi import APIRouter, HTTPException, Response

from backend.repositories import reminders as reminder_repository
from backend.schemas import ScheduledReminderCreate, ReminderRead, ReminderUpdate
from backend.api.mutations import manual


router = APIRouter(tags=["reminders"])


@router.get("/items/{item_id}/reminders", response_model=list[ReminderRead])
def list_reminders(item_id: int):
    result = reminder_repository.list_reminders(item_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return result


@router.post("/items/{item_id}/reminders", response_model=ReminderRead, status_code=201)
def create_reminder(item_id: int, reminder: ScheduledReminderCreate):
    return manual('create_reminder', {**reminder.model_dump(mode='json'), 'item_id': item_id})


@router.patch("/reminders/{reminder_id}", response_model=ReminderRead)
def update_reminder(reminder_id: int, update: ReminderUpdate):
    return manual('update_reminder', update.model_dump(exclude_unset=True, mode='json'), reminder_id)


@router.delete("/reminders/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: int, expected_revision: str | None = None):
    manual('delete_reminder', {'expected_revision': expected_revision}, reminder_id)
    return Response(status_code=204)
