"""HTTP error translation for shared manual/agent record services."""
from fastapi import HTTPException
from pydantic import ValidationError
from backend.services import records


def manual(operation, data=None, record_id=None, timezone_name=None):
    try:
        return records.manual(operation, data, record_id, timezone_name)
    except records.RecordNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except records.RecordConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_context=False)) from None
