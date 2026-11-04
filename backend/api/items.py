"""HTTP endpoints for item creation and retrieval."""

from fastapi import APIRouter, HTTPException, Response
from pydantic import ValidationError

from backend.repositories import items as item_repository
from backend.schemas import ItemCreate, ItemRead, ItemUpdate, ItemSection, ItemType


router = APIRouter(prefix="/items", tags=["items"])


@router.post("", response_model=ItemRead, status_code=201)
def create_item_endpoint(item: ItemCreate):
    return item_repository.create_item(item)


@router.get("", response_model=list[ItemRead])
def list_items_endpoint(section: ItemSection | None = None, type: ItemType | None = None,
                        archived: bool = False):
    return item_repository.list_items(section=section, item_type=type, archived=archived)


@router.get("/{item_id}", response_model=ItemRead)
def get_item_endpoint(item_id: int):
    item = item_repository.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.patch("/{item_id}", response_model=ItemRead)
def update_item_endpoint(item_id: int, update: ItemUpdate):
    try:
        item = item_repository.update_item(item_id, update)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors(include_context=False)) from error
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.delete("/{item_id}", status_code=204)
def delete_item_endpoint(item_id: int):
    if not item_repository.delete_item(item_id):
        raise HTTPException(status_code=404, detail="Item not found")
    return Response(status_code=204)


# These are normal def endpoints because sqlite3 blocks while doing its work.
# FastAPI runs normal def endpoints in a thread pool. Keep each connection's
# creation, use, and closure inside a single repository function.
