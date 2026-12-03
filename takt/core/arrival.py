"""Shared arrival rules and a desktop startup-session trigger; no UI dependencies."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Callable

from .models import Task, now_utc, parse_iso
from .store import Store


def occurrence_key(task: Task) -> str:
    # Editing text does not re-arm an already delivered reminder.
    value = json.dumps([task.id, task.due_at, task.arrival], sort_keys=True)
    return hashlib.sha256(value.encode()).hexdigest()


def android_rules(store: Store) -> list[dict]:
    places = {p.id: p for p in store.list_places()}
    rules = []
    for task in store.list_tasks(include_completed=False):
        if not task.arrival:
            continue
        place = places.get(task.arrival["place_id"])
        if place is None or place.latitude is None:
            continue
        # A future occurrence of a recurring task is armed when its due time comes.
        rules.append({"id": task.id, "key": occurrence_key(task), "title": task.title,
                      "place_name": place.name, "latitude": place.latitude,
                      "longitude": place.longitude, "radius_m": place.radius_m,
                      "delay_minutes": task.arrival["delay_minutes"],
                      "not_before": task.due_at if task.recurrence else None})
    return rules


class DesktopArrival:
    """One arrival per app session, armed only after a complete sync (or offline startup).

    Delivery is remembered per device and task occurrence, across app restarts.
    This is a declared device profile, not a physical presence sensor.
    """

    def __init__(self, store: Store, deliver: Callable[[Task], None], clock=now_utc):
        self.store, self.deliver, self.clock = store, deliver, clock
        self.arrived_at: datetime | None = None
        self.place_id: str | None = None

    def synced(self) -> None:
        place_id = self.store.get_meta("device_place_id", "")
        if not place_id or not self.store.get_place(place_id):
            self.arrived_at, self.place_id = None, None
        elif self.arrived_at is None or self.place_id != place_id:
            self.place_id, self.arrived_at = place_id, self.clock()

    def check_once(self) -> int:
        if self.arrived_at is None or self.store.get_meta("device_place_id") != self.place_id:
            return 0
        if not self.store.get_place(self.place_id):
            return 0
        count = 0
        now = self.clock()
        for task in self.store.list_tasks(include_completed=False):
            if not task.arrival or task.arrival["place_id"] != self.place_id:
                continue
            ready = self.arrived_at + timedelta(minutes=task.arrival["delay_minutes"])
            if task.recurrence and task.due_at:
                ready = max(ready, parse_iso(task.due_at))
            if now < ready:
                continue
            key = "arrival_notified:" + occurrence_key(task)
            if not self.store.claim_meta(key):
                continue
            try:
                self.deliver(task)
            except Exception:
                self.store.release_meta(key)
                raise
            self.store.set_meta(key, "1")
            count += 1
        return count
