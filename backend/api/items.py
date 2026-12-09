"""HTTP endpoints for item creation and retrieval."""

from fastapi import APIRouter, Depends, HTTPException, Response, Query
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from backend.organization import project

from backend.repositories import items as item_repository
from backend.schemas import ItemCreate, ItemRead, ItemUpdate, ItemSection, ItemType, ClearedPage
from backend.api.mutations import manual
from contextlib import closing
from backend.database import get_connection
from backend.repositories import routines


router = APIRouter(prefix="/items", tags=["items"])


def with_recurrence(records):
    with closing(get_connection()) as conn:
        return routines.item_views(conn, records)


def item_timezone(timezone: str | None = None):
    if timezone is not None:
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, 'Use a valid IANA timezone.') from None
    return timezone


@router.post("", response_model=ItemRead, status_code=201)
def create_item_endpoint(item: ItemCreate, timezone=Depends(item_timezone)):
    return with_recurrence([project(manual('create_item', item.model_dump(exclude_unset=True, mode='json'), timezone_name=timezone), timezone)])[0]


@router.get("", response_model=list[ItemRead])
def list_items_endpoint(section: ItemSection | None = None, type: ItemType | None = None,
                        archived: bool = False, timezone=Depends(item_timezone)):
    return with_recurrence(item_repository.list_items(section=section, item_type=type, archived=archived, timezone_name=timezone))


@router.get('/cleared', response_model=ClearedPage)
def cleared_endpoint(query: str | None = Query(default=None, max_length=200), type: ItemType | None = None,
                     limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=5000),
                     timezone=Depends(item_timezone)):
    from backend.repositories import cleared
    return cleared.page(query, type, limit, offset, timezone)


@router.get('/placement-policy')
def placement_policy_endpoint(timezone=Depends(item_timezone)):
    from backend.organization import placement_policy
    return placement_policy(timezone)


@router.get("/{item_id}", response_model=ItemRead)
def get_item_endpoint(item_id: int, timezone=Depends(item_timezone)):
    item = item_repository.get_item(item_id, timezone)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return with_recurrence([item])[0]


@router.patch("/{item_id}", response_model=ItemRead)
def update_item_endpoint(item_id: int, update: ItemUpdate, timezone=Depends(item_timezone)):
    return with_recurrence([project(manual('update_item', update.model_dump(exclude_unset=True, mode='json'), item_id, timezone), timezone)])[0]


@router.delete("/{item_id}", status_code=204)
def delete_item_endpoint(item_id: int, expected_revision: str | None = None):
    manual('delete_item', {'expected_revision': expected_revision}, item_id)
    return Response(status_code=204)


# These are normal def endpoints because sqlite3 blocks while doing its work.
# FastAPI runs normal def endpoints in a thread pool. Keep each connection's
# creation, use, and closure inside a single repository function.
