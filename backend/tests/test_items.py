"""Integration tests against a temporary database, never your saved items."""

from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import database
from backend.repositories import captures as capture_repository
from backend.main import app


class ItemTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database_patch = patch.object(
            database, "DATABASE_PATH", Path(self.directory.name) / "test.sqlite3"
        )
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)

    def test_creation_and_restart_persistence(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/items").json(), [])
            response = client.post("/items", json={"title": "  My task  ", "type": "task"})
            self.assertEqual(response.status_code, 201)
            item = response.json()
            self.assertEqual(item["title"], "My task")
            self.assertIsNone(item["completed_at"])
            self.assertEqual(item["created_at"], item["updated_at"])
            self.assertEqual(client.get(f"/items/{item['id']}").json(), item)
        # A second lifespan runs initialization again on the same file.
        with TestClient(app) as client:
            self.assertEqual(client.get("/items").json(), [item])
            completed = client.post("/items", json={
                "title": "Finished", "type": "task", "section": "cleared"
            }).json()
            self.assertEqual(completed["completed_at"], completed["created_at"])
            self.assertEqual(client.get("/items").json()[0]["id"], completed["id"])

    def test_invalid_requests_and_missing_items(self):
        with TestClient(app) as client:
            for payload in (
                {"title": "   "}, {"title": ""}, {"title": "x", "type": "other"},
                {"title": "x", "section": "other"},
                {"title": "x", "type": "note", "section": "cleared"},
                {"title": "x", "unsupported_field": "value"},
                {"title": "x", "completed_at": "2026-11-04T12:00:00Z"},
            ):
                with self.subTest(payload=payload):
                    self.assertEqual(client.post("/items", json=payload).status_code, 422)
            self.assertEqual(client.get("/items/999").status_code, 404)
            self.assertEqual(client.get("/items/invalid").status_code, 422)
            self.assertEqual(client.get("/items").json(), [])

    def test_edit_complete_reopen_and_delete(self):
        with TestClient(app) as client:
            original = client.post("/items", json={
                "title": "Task", "type": "task", "description": "Details"
            }).json()
            url = f"/items/{original['id']}"
            completed = client.patch(url, json={"section": "cleared"}).json()
            self.assertIsNotNone(completed["completed_at"])
            edited = client.patch(url, json={"title": "  The project's task  "}).json()
            self.assertEqual(edited["title"], "The project's task")
            self.assertEqual(edited["description"], "Details")
            self.assertEqual(edited["completed_at"], completed["completed_at"])
            self.assertEqual(edited["created_at"], original["created_at"])
            self.assertGreaterEqual(edited["updated_at"], completed["updated_at"])
            self.assertEqual(client.patch(url, json={}).json(), edited)
            reopened = client.patch(url, json={"section": "inbox", "description": None}).json()
            self.assertIsNone(reopened["completed_at"])
            self.assertIsNone(reopened["description"])
        with TestClient(app) as client:
            self.assertEqual(client.get(url).json(), reopened)
            response = client.delete(url)
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.content, b"")
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.delete(url).status_code, 404)
            self.assertEqual(client.patch(url, json={"title": "Absent"}).status_code, 404)
        with TestClient(app) as client:
            self.assertEqual(client.get("/items").json(), [])

    def test_patch_validation_preserves_saved_data(self):
        with TestClient(app) as client:
            original = client.post("/items", json={"title": "Note"}).json()
            url = f"/items/{original['id']}"
            for changes in ({"title": None}, {"title": "  "}, {"type": None},
                            {"section": None}, {"section": "cleared"},
                            {"section": "invalid"}, {"completed_at": None}):
                with self.subTest(changes=changes):
                    self.assertEqual(client.patch(url, json=changes).status_code, 422)
                    self.assertEqual(client.get(url).json(), original)
            # Validate against the merged state, allowing valid simultaneous changes.
            response = client.patch(url, json={"type": "task", "section": "cleared"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(client.patch(url, json={"type": "note"}).status_code, 422)
            self.assertEqual(client.patch(url, json={"type": "note", "section": "inbox"}).status_code, 200)

    def test_filters(self):
        with TestClient(app) as client:
            for payload in ({"title": "Note"}, {"title": "Task", "type": "task"},
                            {"title": "Focus", "type": "task", "section": "in_focus"}):
                self.assertEqual(client.post("/items", json=payload).status_code, 201)
            self.assertEqual(len(client.get("/items?type=task").json()), 2)
            self.assertEqual(len(client.get("/items?section=inbox").json()), 2)
            self.assertEqual(len(client.get("/items?section=inbox&type=task").json()), 1)
            self.assertEqual(client.get("/items?section=in_focus&type=note").json(), [])
            self.assertEqual(client.get("/items?type=invalid").status_code, 422)
            self.assertEqual(client.get("/items?section=invalid").status_code, 422)

    def test_scheduling_precision_and_patch(self):
        with TestClient(app) as client:
            valid = (
                {"due_date": "2026-11-06"},
                {"due_at": "2026-11-06T17:00:00-05:00"},
                {"due_window_start": "2026-11-09", "due_window_end": "2026-11-15", "due_text": "next week"},
                {"due_text": "when things settle down"},
            )
            for schedule in valid:
                with self.subTest(schedule=schedule):
                    response = client.post("/items", json={"title": "Task", "type": "task", **schedule})
                    self.assertEqual(response.status_code, 201, response.text)
                    if "due_at" in schedule:
                        self.assertEqual(response.json()["due_at"], "2026-11-06T22:00:00Z")
            for schedule in (
                {"due_date": "2026-02-30"}, {"due_date": "2026-11-06T00:00:00Z"},
                {"due_at": "2026-11-06T17:00:00"}, {"due_window_start": "2026-11-09"},
                {"due_window_start": "2026-11-15", "due_window_end": "2026-11-09"},
                {"due_date": "2026-11-06", "due_at": "2026-11-06T17:00:00Z"},
            ):
                self.assertEqual(client.post("/items", json={"title": "Invalid", **schedule}).status_code, 422)
            item = client.post("/items", json={"title": "Switch precision", "due_date": "2026-11-06"}).json()
            url = f"/items/{item['id']}"
            self.assertEqual(client.patch(url, json={"due_at": "2026-11-06T17:00:00Z"}).status_code, 422)
            self.assertEqual(client.get(url).json(), item)
            changed = client.patch(url, json={"due_date": None, "due_at": "2026-11-06T17:00:00Z"})
            self.assertEqual(changed.status_code, 200)
            self.assertIsNone(changed.json()["due_date"])

    def test_archive_does_not_complete_or_reorganize(self):
        with TestClient(app) as client:
            item = client.post("/items", json={"title": "Useful note", "section": "on_horizon"}).json()
            url = f"/items/{item['id']}"
            archived = client.patch(url, json={"archived": True}).json()
            self.assertIsNotNone(archived["archived_at"])
            self.assertIsNone(archived["completed_at"])
            self.assertEqual(archived["section"], "on_horizon")
            self.assertEqual(client.get("/items").json(), [])
            self.assertEqual(client.get("/items?archived=true").json(), [archived])
            self.assertEqual(client.get(url).json(), archived)
            self.assertEqual(client.patch(url, json={"archived": True}).json()["archived_at"], archived["archived_at"])
            restored = client.patch(url, json={"archived": False}).json()
            self.assertIsNone(restored["archived_at"])
            self.assertEqual(client.get("/items").json(), [restored])

    def test_capture_preserves_input_after_edit_and_delete(self):
        text = "  Maybe discuss the project\nscope.  "
        with TestClient(app) as client:
            response = client.post("/captures", json={"text": text})
            self.assertEqual(response.status_code, 201, response.text)
            result = response.json()
            capture = result["capture"]
            item = result["items"][0]
            self.assertEqual(capture["text"], text)
            self.assertEqual(item["capture_id"], capture["id"])
            self.assertEqual((item["type"], item["section"]), ("note", "inbox"))
            self.assertEqual(client.patch(f"/items/{item['id']}", json={"title": "Discuss the project", "type": "task"}).status_code, 200)
        with TestClient(app) as client:
            url = f"/captures/{capture['id']}"
            self.assertEqual(client.get(url).json()["capture"], capture)
            client.delete(f"/items/{item['id']}")
            self.assertEqual(client.get(url).json(), {"capture": capture, "items": []})
            self.assertEqual(client.get("/captures/999").status_code, 404)
            self.assertEqual(client.post("/captures", json={"text": "   "}).status_code, 422)

    def test_capture_transaction_rolls_back_partial_failure(self):
        with TestClient(app) as client:
            with patch.object(capture_repository, "insert_item", side_effect=RuntimeError("Test failure")):
                with self.assertRaises(RuntimeError):
                    client.post("/captures", json={"text": "Do not partially save"})
            self.assertEqual(client.get("/items").json(), [])
            connection = database.get_connection()
            try:
                self.assertEqual(connection.execute("SELECT count(*) FROM captures").fetchone()[0], 0)
            finally:
                connection.close()

    def test_reminder_lifecycle_and_cascade(self):
        with TestClient(app) as client:
            item = client.post("/items", json={"title": "Finish lab", "type": "task"}).json()
            url = f"/items/{item['id']}/reminders"
            self.assertEqual(client.get(url).json(), [])
            reminders = []
            for payload in (
                {"remind_window_start": "2026-11-09", "remind_window_end": "2026-11-15", "remind_text": "next week"},
                {"remind_text": "when I have time"},
                {"remind_date": "2026-11-06"},
                {"remind_at": "2026-11-06T19:00:00-05:00"},
            ):
                response = client.post(url, json=payload)
                self.assertEqual(response.status_code, 201, response.text)
                reminders.append(response.json())
            self.assertEqual(len(client.get(url).json()), 4)
            self.assertEqual(reminders[-1]["remind_at"], "2026-11-07T00:00:00Z")
            self.assertIsNone(reminders[0]["remind_at"])
            self.assertEqual(client.get(f"/items/{item['id']}").json(), item)
            reminder_url = f"/reminders/{reminders[0]['id']}"
            dismissed = client.patch(reminder_url, json={"status": "dismissed"}).json()
            self.assertEqual(dismissed["status"], "dismissed")
            self.assertEqual(client.patch(reminder_url, json={}).json(), dismissed)
            client.patch(f"/items/{item['id']}", json={"section": "cleared"})
            self.assertEqual(client.get(url).json()[1]["status"], "pending")
        with TestClient(app) as client:
            self.assertEqual(len(client.get(url).json()), 4)
            self.assertEqual(client.delete(reminder_url).status_code, 204)
            self.assertEqual(client.delete(reminder_url).status_code, 404)
            client.delete(f"/items/{item['id']}")
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.patch(f"/reminders/{reminders[1]['id']}", json={"status": "dismissed"}).status_code, 404)
            connection = database.get_connection()
            try:
                self.assertEqual(connection.execute("SELECT count(*) FROM reminders").fetchone()[0], 0)
            finally:
                connection.close()

    def test_reminder_validation_and_precision_changes(self):
        with TestClient(app) as client:
            item_id = client.post("/items", json={"title": "Task"}).json()["id"]
            url = f"/items/{item_id}/reminders"
            for payload in ({}, {"remind_text": "  "}, {"remind_window_start": "2026-11-09"},
                            {"remind_date": "2026-02-30"}, {"remind_at": "2026-11-09T09:00:00"},
                            {"remind_window_start": "2026-11-15", "remind_window_end": "2026-11-09"},
                            {"remind_date": "2026-11-06", "remind_at": "2026-11-06T12:00:00Z"},
                            {"remind_text": "later", "status": "delivered"}):
                self.assertEqual(client.post(url, json=payload).status_code, 422)
            original = client.post(url, json={"remind_date": "2026-11-06"}).json()
            reminder_url = f"/reminders/{original['id']}"
            for payload in ({"status": None}, {"status": "delivered"}, {"remind_date": None},
                            {"remind_at": "2026-11-06T12:00:00Z"}):
                self.assertEqual(client.patch(reminder_url, json=payload).status_code, 422)
                self.assertEqual(client.get(url).json(), [original])
            result = client.patch(reminder_url, json={"remind_date": None, "remind_at": "2026-11-06T12:00:00Z"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(client.post("/items/999/reminders", json={"remind_text": "later"}).status_code, 404)

    def test_reopen_restores_section_across_restart(self):
        for section in ("in_focus", "on_horizon", "inbox"):
            with self.subTest(section=section):
                expected_section = "in_focus" if section == "inbox" else section
                with TestClient(app) as client:
                    item = client.post("/items", json={
                        "title": "Organized task", "type": "task", "section": section
                    }).json()
                    url = f"/items/{item['id']}"
                    cleared = client.patch(url, json={"completed": True})
                    self.assertEqual(cleared.status_code, 200, cleared.text)
                    self.assertEqual(cleared.json()["previous_section"], expected_section)
                    timestamp = cleared.json()["completed_at"]
                    # Repeated completion and ordinary edits must not overwrite origin/history.
                    self.assertEqual(client.patch(url, json={"completed": True}).json()["completed_at"], timestamp)
                    self.assertEqual(client.patch(url, json={"title": "Edited task"}).json()["previous_section"], expected_section)
                with TestClient(app) as client:
                    reopened = client.patch(url, json={"completed": False})
                    self.assertEqual(reopened.status_code, 200, reopened.text)
                    self.assertEqual(reopened.json()["section"], expected_section)
                    self.assertIsNone(reopened.json()["completed_at"])
                    self.assertEqual(reopened.json()["created_at"], item["created_at"])

    def test_inbox_does_not_replace_an_organized_return_section(self):
        with TestClient(app) as client:
            item = client.post("/items", json={
                "title": "Organized task", "type": "task", "section": "on_horizon"
            }).json()
            url = f"/items/{item['id']}"
            moved = client.patch(url, json={"section": "inbox"}).json()
            self.assertEqual(moved["previous_section"], "on_horizon")
            for _ in range(2):
                cleared = client.patch(url, json={"completed": True}).json()
                self.assertEqual(cleared["previous_section"], "on_horizon")
                reopened = client.patch(url, json={"completed": False}).json()
                self.assertEqual(reopened["section"], "on_horizon")
                client.patch(url, json={"section": "inbox"})
            # Explicit user organization is still allowed.
            client.patch(url, json={"completed": True})
            self.assertEqual(client.patch(url, json={"completed": False, "section": "inbox"}).json()["section"], "inbox")

    def test_legacy_inbox_return_section_reopens_in_focus(self):
        with TestClient(app) as client:
            item = client.post("/items", json={
                "title": "Legacy completed task", "type": "task", "section": "cleared"
            }).json()
            connection = database.get_connection()
            try:
                connection.execute("UPDATE items SET previous_section = 'inbox' WHERE id = ?", (item["id"],))
                connection.commit()
            finally:
                connection.close()
            reopened = client.patch(f"/items/{item['id']}", json={"completed": False})
            self.assertEqual(reopened.json()["section"], "in_focus")

    def test_explicit_reopen_destination_and_completion_validation(self):
        with TestClient(app) as client:
            task = client.post("/items", json={
                "title": "Task", "type": "task", "section": "in_focus"
            }).json()
            url = f"/items/{task['id']}"
            # Completion from the editor's section selector records the origin too.
            self.assertEqual(client.patch(url, json={"section": "cleared"}).json()["previous_section"], "in_focus")
            result = client.patch(url, json={"completed": False, "section": "on_horizon"})
            self.assertEqual(result.json()["section"], "on_horizon")
            self.assertEqual(client.patch(url, json={"completed": True}).json()["previous_section"], "on_horizon")
            self.assertEqual(client.patch(url, json={"completed": False}).json()["section"], "on_horizon")
            original = client.get(url).json()
            for body in ({"completed": None}, {"completed": False, "section": "cleared"},
                         {"completed": True, "section": "inbox"}, {"previous_section": "inbox"}):
                self.assertEqual(client.patch(url, json=body).status_code, 422)
                self.assertEqual(client.get(url).json(), original)
            note = client.post("/items", json={"title": "Note"}).json()
            self.assertEqual(client.patch(f"/items/{note['id']}", json={"completed": True}).status_code, 422)

    def test_reopening_without_origin_falls_back_to_focus_and_preserves_order(self):
        with TestClient(app) as client:
            old = client.post("/items", json={
                "title": "Completed without an origin", "type": "task", "section": "cleared"
            }).json()
            new = client.post("/items", json={"title": "New task", "type": "task"}).json()
            self.assertIsNone(old["previous_section"])
            reopened = client.patch(f"/items/{old['id']}", json={"completed": False}).json()
            self.assertEqual(reopened["section"], "in_focus")
            self.assertEqual([item["id"] for item in client.get("/items").json()], [new["id"], old["id"]])

    def test_upgrade_original_database_preserves_rows(self):
        connection = database.get_connection()
        try:
            connection.execute("""CREATE TABLE items (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT,
                type TEXT NOT NULL, section TEXT NOT NULL, completed_at TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            connection.execute("""INSERT INTO items VALUES
                (1, 'Existing task', NULL, 'task', 'inbox', NULL,
                 '2026-11-04T12:00:00Z', '2026-11-04T12:00:00Z')""")
            connection.commit()
        finally:
            connection.close()
        for _ in range(2):
            with TestClient(app) as client:
                item = client.get("/items/1").json()
                self.assertEqual(item["title"], "Existing task")
                self.assertIsNone(item["capture_id"])
                self.assertIsNone(item["due_date"])
                self.assertIsNone(item["previous_section"])
                self.assertEqual(client.post("/items/1/reminders", json={"remind_text": "later"}).status_code, 201)

    def test_database_constraints_and_foreign_keys(self):
        database.initialize_database()
        connection = database.get_connection()
        try:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """INSERT INTO items (title, type, section, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    ("Invalid completed note", "note", "cleared", "now", "now"),
                )
            connection.rollback()
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
