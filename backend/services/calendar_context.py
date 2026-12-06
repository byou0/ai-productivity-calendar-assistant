"""Request-scoped Calendar persistence; PostgreSQL never falls back to SQLite."""
from contextlib import contextmanager
from contextvars import ContextVar

_binding=ContextVar('calendar_persistence',default=None)


@contextmanager
def bind(repository,config):
    token=_binding.set((repository,config))
    try: yield
    finally: _binding.reset(token)


def configuration():
    value=_binding.get()
    return value[1] if value else None


class Repository:
    def __getattr__(self,name):
        value=_binding.get()
        if value: return getattr(value[0],name)
        from backend.postgres.database import enabled
        if enabled():
            from backend.services.calendar_errors import CalendarFailure
            raise CalendarFailure(503,'calendar_scope_required','An authenticated Calendar context is required.')
        from backend.repositories import calendar
        return getattr(calendar,name)


repository=Repository()


def changed(account_id,calendar_id,event_id):
    value=_binding.get()
    if value:
        value[0].notification_changed(account_id,calendar_id,event_id)
        return
    from backend.services.notifications import calendar_changed
    calendar_changed(account_id,calendar_id,event_id)


def before_write(account_id,calendar_id,event_id):
    value=_binding.get()
    if value and event_id: value[0].check_notification_dependencies(account_id,calendar_id,event_id)
