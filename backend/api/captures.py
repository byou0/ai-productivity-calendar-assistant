"""Quick Capture endpoints; original input remains separate from editable items."""

from fastapi import APIRouter, HTTPException

from backend.repositories import captures as capture_repository
from backend.schemas import CaptureCreate, CaptureResult


router = APIRouter(prefix="/captures", tags=["captures"])


@router.post("", response_model=CaptureResult, status_code=201)
def create_capture(capture: CaptureCreate):
    return capture_repository.create_capture(capture)


@router.get("/{capture_id}", response_model=CaptureResult)
def get_capture(capture_id: int):
    result = capture_repository.get_capture(capture_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Capture not found")
    return result
