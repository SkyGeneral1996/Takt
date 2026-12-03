import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from takt.core.arrival import DesktopArrival, android_rules, occurrence_key
from takt.core.models import Place, Task
from takt.core.scheduler import ReminderScheduler
from takt.core.store import Store
from takt.sync.engine import SyncEngine
from takt.transfer import build_payload, apply_payload
from test_sync import FakeCloud


class ArrivalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "test.db", "desktop")
        self.addCleanup(self.store.close)
        self.home = self.store.save_place(Place(id="home", latitude=55.75, longitude=37.62))
        self.now = datetime(2026, 12, 3, 10, tzinfo=timezone.utc)
        self.calls = []
        self.desktop = DesktopArrival(self.store, self.calls.append, clock=lambda: self.now)

    def task(self, **kwargs):
        return self.store.save_task(Task(title="Счётчики", arrival={"place_id": "home", "delay_minutes": 10}, **kwargs))

    def arm(self):
        self.store.set_meta("device_place_id", "home")
        self.desktop.synced()

    def test_waits_ten_minutes_after_full_sync(self):
        self.task(); self.arm()
        self.now += timedelta(minutes=9, seconds=59)
        self.assertEqual(self.desktop.check_once(), 0)
        self.now += timedelta(seconds=1)
        self.assertEqual(self.desktop.check_once(), 1)
        self.assertEqual(self.desktop.check_once(), 0)

    def test_no_profile_or_no_sync_does_not_arm(self):
        self.task(); self.desktop.synced()
        self.now += timedelta(hours=1)
        self.assertEqual(self.desktop.check_once(), 0)
        self.store.set_meta("device_place_id", "home")
        self.assertEqual(self.desktop.check_once(), 0)

    def test_repeated_sync_does_not_reset_delay(self):
        self.task(); self.arm()
        self.now += timedelta(minutes=9); self.desktop.synced()
        self.now += timedelta(minutes=1)
        self.assertEqual(self.desktop.check_once(), 1)

    def test_completed_and_deleted_tasks_cancel_pending(self):
        task = self.task(); self.arm(); self.store.complete_task(task.id)
        self.now += timedelta(minutes=11)
        self.assertEqual(self.desktop.check_once(), 0)
        other = self.task(); self.store.delete_task(other.id)
        self.assertEqual(self.desktop.check_once(), 0)
        self.assertEqual(android_rules(self.store), [])

    def test_deleted_place_disables_trigger_and_android_rule(self):
        self.task(); self.arm(); self.store.delete_place("home")
        self.now += timedelta(minutes=11)
        self.assertEqual(self.desktop.check_once(), 0)
        self.assertEqual(android_rules(self.store), [])

    def test_changed_profile_cancels_wait(self):
        self.task(); self.arm(); self.store.set_meta("device_place_id", "")
        self.now += timedelta(minutes=11)
        self.assertEqual(self.desktop.check_once(), 0)

    def test_restart_does_not_duplicate_delivered_occurrence(self):
        self.task(); self.arm(); self.now += timedelta(minutes=10)
        self.desktop.check_once()
        second = DesktopArrival(self.store, self.calls.append, clock=lambda: self.now)
        second.synced(); self.now += timedelta(minutes=10)
        self.assertEqual(second.check_once(), 0)
        self.assertEqual(len(self.calls), 1)

    def test_notification_failure_is_retried(self):
        self.task(); self.arm(); self.now += timedelta(minutes=10)
        def fail(t): raise RuntimeError("Notifications disabled")
        self.desktop.deliver = fail
        with self.assertRaises(RuntimeError): self.desktop.check_once()
        self.desktop.deliver = self.calls.append
        self.assertEqual(self.desktop.check_once(), 1)

    def test_time_scheduler_does_not_deliver_arrival_tasks(self):
        self.task(due_at="2020-01-01T00:00:00+00:00")
        self.assertEqual(ReminderScheduler(self.store, self.calls.append).check_once(), 0)

    def test_rule_exports_delay_and_coordinates(self):
        task = self.task()
        rule, = android_rules(self.store)
        self.assertEqual(rule["delay_minutes"], 10)
        self.assertEqual(rule["latitude"], 55.75)
        self.assertEqual(rule["key"], occurrence_key(task))

    def test_desktop_place_without_coordinates(self):
        self.store.save_place(Place(id="home")); self.task(); self.arm()
        self.now += timedelta(minutes=10)
        self.assertEqual(self.desktop.check_once(), 1)
        self.assertEqual(android_rules(self.store), [])

    def test_text_edit_does_not_rearm_but_new_occurrence_does(self):
        task = self.task(); key = occurrence_key(task)
        task.title = "Другое название"; self.store.save_task(task)
        self.assertEqual(occurrence_key(task), key)
        task.due_at = "2027-01-01T10:00:00+00:00"
        self.assertNotEqual(occurrence_key(task), key)

    def test_future_recurrence_waits_until_eligible(self):
        self.task(due_at=(self.now + timedelta(days=1)).isoformat(), recurrence={"freq": "monthly"})
        self.arm(); self.now += timedelta(minutes=11)
        self.assertEqual(self.desktop.check_once(), 0)
        self.now += timedelta(days=1)
        self.assertEqual(self.desktop.check_once(), 1)
        self.assertIsNotNone(android_rules(self.store)[0]["not_before"])

    def test_places_rules_and_deletion_roundtrip_through_cloud(self):
        other = Store(Path(self.tmp.name) / "other.db", "phone")
        self.addCleanup(other.close)
        task = self.task(); self.store.set_meta("device_place_id", "home")
        cloud = FakeCloud()
        SyncEngine(self.store, cloud).sync(); SyncEngine(other, cloud).sync()
        self.assertEqual(other.get_place("home").latitude, 55.75)
        self.assertEqual(other.get_task(task.id).arrival["delay_minutes"], 10)
        self.assertIsNone(other.get_meta("device_place_id"))
        other.delete_place("home"); SyncEngine(other, cloud).sync(); SyncEngine(self.store, cloud).sync()
        self.assertIsNone(self.store.get_place("home"))

    def test_backup_carries_places_but_not_device_profile(self):
        self.task(); self.store.set_meta("device_place_id", "home")
        other = Store(Path(self.tmp.name) / "restore.db", "restore")
        self.addCleanup(other.close)
        apply_payload(other, build_payload(self.store))
        self.assertEqual(other.get_place("home").name, "Дом")
        self.assertEqual(len(android_rules(other)), 1)
        self.assertIsNone(other.get_meta("device_place_id"))

    def test_invalid_places_rejected(self):
        for kwargs in ({"latitude": 91, "longitude": 0}, {"latitude": float("nan"), "longitude": 0},
                       {"latitude": 10}, {"radius_m": 5}, {"radius_m": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.store.save_place(Place(**kwargs))

    def test_invalid_remote_arrival_rejected(self):
        task = self.task()
        event = next(e for e in self.store.local_events() if e["entity"] == "task")
        for delay in (0, -1, 1441, True, "10"):
            event["payload"]["arrival"]["delay_minutes"] = delay
            with self.subTest(delay=delay), self.assertRaises(ValueError):
                Store.validate_event(event)

    def test_migrate_v1_backup_preserves_tasks(self):
        path = Path(self.tmp.name) / "v1.db"
        s = Store(path, "v1"); task = s.save_task(Task(title="Старая задача"))
        s._conn.execute("PRAGMA user_version=1"); s._conn.commit(); s.close()
        s = Store(path); self.addCleanup(s.close)
        self.assertEqual(s.get_task(task.id).title, "Старая задача")
        self.assertTrue(path.with_name("v1.pre-v2.db").exists())


class ArrivalUiTests(unittest.TestCase):
    def setUp(self):
        from test_ui_dialogs import FakePage
        from takt.ui.app import TaktApp
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "ui.db", "ui")
        self.addCleanup(self.store.close)
        self.store.save_place(Place(id="home"))
        self.app = TaktApp(FakePage(), self.store); self.app.scheduler.stop()

    def test_help_and_places_build(self):
        from takt.ui.help_view import open_help
        from takt.ui.places import open_places, edit_place
        open_help(self.app); open_places(self.app)
        edit_place(self.app, self.store.get_place("home"), lambda: None)
        self.assertEqual(len(self.app.page.dialogs), 3)

    def test_partial_sync_does_not_arm_desktop(self):
        self.store.set_meta("device_place_id", "home")
        self.app.reminders.after_sync(SimpleNamespace(errors=["network"], skipped=1))
        self.assertIsNone(self.app.reminders.desktop.arrived_at)
        self.app.reminders.after_sync(SimpleNamespace(errors=[], skipped=0))
        self.assertIsNotNone(self.app.reminders.desktop.arrived_at)
