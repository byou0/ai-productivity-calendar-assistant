"""Read-only brief endpoint. PostgreSQL identity comes exclusively from JWT dependency."""
from datetime import datetime, timezone
from contextlib import nullcontext
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from backend.api.items import item_timezone
from backend.services import daily_brief as service
from backend.preferences import current


class BriefRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    refresh: bool=False
    include_calendar: bool=False


def router(verifier=lambda:None, database=lambda:None):
    routes=APIRouter(tags=['Daily brief'])
    @routes.post('/daily-brief')
    def brief(body:BriefRequest,user=Depends(verifier),pool=Depends(database),zone=Depends(item_timezone)):
        zone=zone or 'UTC'
        now=datetime.now(timezone.utc)
        if user is not None:
            from backend.postgres.daily_brief import Repository
        else:
            from backend.repositories.daily_brief import Repository
        repository=Repository(pool,user) if user is not None else Repository()
        tasks,routines=repository.collect(zone)
        events=[]
        if body.include_calendar:
            try:
                from backend.postgres.calendar import scope
                from backend.ai.calendar_tools import account_id
                with scope(pool,user) if user is not None else nullcontext():
                    events=service.calendar_events(account_id(),zone,now)
            except Exception:
                pass
        candidates=service.sources(tasks,routines,events,now,zone)
        return service.generate(repository,candidates,zone,body.include_calendar,body.refresh,now,ai_enabled=bool((current.get() or {}).get('daily_brief_ai_enabled',False)))
    return routes
