"""Pure item lifecycle rules shared by SQLite and PostgreSQL repositories."""
from datetime import datetime, timezone
from uuid import uuid4
from backend.schemas import ItemCreate

TASK_SECTIONS = ('in_focus', 'on_horizon')


def create_fields(item, capture_id=None):
    from backend.preferences import current
    pref=current.get() or {}
    if item.type == 'task' and 'section' not in item.model_fields_set and pref:
        placement=pref.get('default_placement','automatic')
        item=item.model_copy(update={'section':'in_focus' if placement=='automatic' else placement, 'section_mode':'automatic' if placement=='automatic' else 'manual'})
    fields = item.model_dump(mode='json', exclude={'recurrence_schedule', 'notification'})
    if item.recurrence_schedule:
        from backend.recurrence import DUE_FIELDS
        fields.update({key: None for key in DUE_FIELDS})
    stamp = datetime.now(timezone.utc).isoformat()
    fields.update(completed_at=stamp if item.section == 'cleared' else None,
        created_at=stamp, updated_at=stamp, capture_id=capture_id, revision=uuid4().hex,
        section_origin='explicit' if 'section' in item.model_fields_set else 'default',
        section_mode=item.section_mode or ('manual' if 'section' in item.model_fields_set else 'automatic'))
    return fields

def task_return_section(item: dict) -> str:
    """Reopened tasks return to an organized task group, never automatically to Inbox."""
    if item["section"] in TASK_SECTIONS:
        return item["section"]
    if item["previous_section"] in TASK_SECTIONS:
        return item["previous_section"]
    return "in_focus"


def update_fields(existing, update, visible):
    changes = update.model_dump(exclude_unset=True, mode='json')
    expected = changes.pop("expected_revision", None)
    if expected is not None and expected != existing["revision"]:
        from backend.services.records import RecordConflict
        raise RecordConflict("This record changed. Reload it before saving.")
    if not changes:
        return None
    archived = changes.pop("archived", None)
    completed = changes.pop("completed", None)
    if changes.get('section_mode') == 'manual' and 'section' not in changes and not existing['completed_at']:
        # Pin the section the user sees, which may differ from the persisted base.
        changes['section'] = visible['section']
    values = {key: existing[key] for key in ItemCreate.model_fields if key not in ('recurrence_schedule', 'notification')}
    values.update(changes)
    if completed is True:
        values["section"] = "cleared"
    elif completed is False and "section" not in changes and existing["section"] == "cleared":
        values["section"] = task_return_section(existing)
    # Field-level validation alone cannot detect conflicts with saved fields.
    validated = ItemCreate.model_validate(values)
    now = datetime.now(timezone.utc).isoformat()
    completed_at = (
        (existing["completed_at"] or now) if validated.section == "cleared" else None
    )
    fields = validated.model_dump(mode="json")
    fields.pop('recurrence_schedule', None)
    fields.pop('notification', None)
    fields.update(completed_at=completed_at, updated_at=now, revision=uuid4().hex)
    if "section" in changes:
        fields["section_origin"] = "explicit"
        if changes['section'] != 'cleared' and 'section_mode' not in changes:
            fields['section_mode'] = 'manual'
    if existing["section"] != "cleared" and validated.section == "cleared":
        fields["previous_section"] = task_return_section(visible)
    elif existing["section"] in TASK_SECTIONS and validated.section == "inbox":
        # Keep the last organized group even if an item is temporarily moved to Inbox.
        fields["previous_section"] = existing["section"]
    if archived is not None:
        fields["archived_at"] = (existing["archived_at"] or now) if archived else None
    return fields
