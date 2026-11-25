"""Bounded parameterized SELECTs used only by the read-only agent tools."""

from contextlib import closing
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from backend.database import get_connection
from backend.organization import project, select_items


def page(rows, limit, offset):
    return {"records": [dict(row) for row in rows[:limit]], "has_more": len(rows) > limit,
            "limit": limit, "offset": offset}


def find_items(args, lower, upper, timezone="UTC"):
    clauses, values = [], []
    if args.archive != "all":
        clauses.append("archived_at IS NULL" if args.archive == "active" else "archived_at IS NOT NULL")
    if args.status != "all":
        clauses.append("completed_at IS NULL" if args.status == "open" else "completed_at IS NOT NULL")
    for column, value in (("effective_section", args.section), ("type", args.type)):
        if value is not None:
            clauses.append(f"{column} = ?")
            values.append(value)
    if args.query is not None:
        # Escape LIKE metacharacters: user text is literal, never a wildcard or SQL.
        text = args.query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(title LIKE ? ESCAPE '\\' OR coalesce(description, '') LIKE ? ESCAPE '\\')")
        values.extend([f"%{text}%"] * 2)
    if args.has_reminders is not None:
        clauses.append(("" if args.has_reminders else "NOT ") + "EXISTS (SELECT 1 FROM reminders r WHERE r.item_id = items.id)")
    if lower or upper:
        date_parts, date_values, instant_parts, instant_values, window_parts, window_values = [], [], [], [], [], []
        if args.due_from:
            date_parts.append("due_date >= ?")
            date_values.append(args.due_from.isoformat())
            instant_parts.append("julianday(due_at) >= julianday(?)")
            instant_values.append(lower.isoformat())
            window_parts.append("due_window_end >= ?")
            window_values.append(args.due_from.isoformat())
        if args.due_through:
            date_parts.append("due_date <= ?")
            date_values.append(args.due_through.isoformat())
            instant_parts.append("julianday(due_at) < julianday(?)")
            instant_values.append(upper.isoformat())
            window_parts.append("due_window_start <= ?")
            window_values.append(args.due_through.isoformat())
        clauses.append("((" + " AND ".join(date_parts) + ") OR (" + " AND ".join(instant_parts) + ") OR (" + " AND ".join(window_parts) + "))")
        values.extend(date_values + instant_values + window_values)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with closing(get_connection()) as connection:
        order = "created_at DESC, id DESC"
        if args.order == "deadline":
            zone = ZoneInfo(timezone)

            def deadline_key(due_date, due_at):
                if due_at:
                    return datetime.fromisoformat(due_at.replace("Z", "+00:00")).timestamp()
                if due_date:
                    # Sorting only: date-only deadlines last through their local day.
                    day = date.fromisoformat(due_date)
                    if day == date.max:
                        return datetime.combine(day, time.max, zone).timestamp()
                    return datetime.combine(day + timedelta(days=1), time.min, zone).timestamp()
                return None

            connection.create_function("agent_deadline_key", 2, deadline_key)
            order = """CASE WHEN due_date IS NOT NULL OR due_at IS NOT NULL THEN 0
                            WHEN due_window_start IS NOT NULL THEN 1 ELSE 2 END,
                       agent_deadline_key(due_date, due_at), due_window_start,
                       created_at DESC, id DESC"""
        rows = connection.execute(select_items(connection, timezone) + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                                  (*values, args.limit + 1, args.offset)).fetchall()
        result = page(rows, args.limit, args.offset)
        result['records'] = [project(row, timezone) for row in result['records']]
        result["search"] = {"query": args.query, "match": "literal_substring", "order": args.order}
        if args.query is not None and not result["records"]:
            result["search"]["notice"] = "No literal matches in this filter scope. For existing-record lookup, try reasonable alternative terms before claiming absence. For a new capture, this empty result does not block creation; do not exhaustively search to prove absence. Keep completion/archive/type scope appropriate."
        return result


def get_capture(capture_id, limit, offset, timezone_name=None):
    with closing(get_connection()) as connection:
        capture = connection.execute("SELECT * FROM captures WHERE id = ?", (capture_id,)).fetchone()
        if capture is None:
            return None
        rows = connection.execute(select_items(connection, timezone_name) + " WHERE capture_id = ? ORDER BY id LIMIT ? OFFSET ?",
                                  (capture_id, limit + 1, offset)).fetchall()
        result = page(rows, limit, offset)
        result['records'] = [project(row, timezone_name) for row in result['records']]
        return {"capture": dict(capture), "items": result}


def list_reminders(item_id, status, limit, offset):
    with closing(get_connection()) as connection:
        if connection.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
            return None
        clause = " AND status = ?" if status != "all" else ""
        values = (item_id, status) if clause else (item_id,)
        rows = connection.execute("SELECT * FROM reminders WHERE item_id = ?" + clause + " ORDER BY id LIMIT ? OFFSET ?",
                                  (*values, limit + 1, offset)).fetchall()
        return page(rows, limit, offset)
