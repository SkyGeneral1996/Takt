"""Flet platform adapters. Android delivery itself lives in the native extension."""
from __future__ import annotations

import asyncio
import hashlib
import logging

import flet as ft

from .core.arrival import DesktopArrival, android_rules
from .core.models import Task
from .update import is_android

log = logging.getLogger(__name__)


class Reminders:
    def __init__(self, app):
        self.app, self.store, self.page = app, app.store, app.page
        self.android = not getattr(self.page, "web", False) and (
            is_android() or getattr(self.page, "platform", None) == ft.PagePlatform.ANDROID)
        self.native = None
        self.notifications = None
        self.lock = asyncio.Lock()
        self.status_text = "Геонапоминания не включены"
        self.closed = False
        self.desktop = DesktopArrival(self.store, self.deliver)
        # Test doubles do not own a native client/session.
        if not isinstance(self.page, ft.Page):
            return
        if self.android:
            from flet_takt_arrival import TaktArrival
            self.native = TaktArrival()
            if self.native not in self.page.services:
                self.page.services.append(self.native)
        else:
            import flet_notifications as fn
            self.notifications = fn.Notifications(
                windows_app_name="Takt", windows_app_user_model_id="com.takt.Takt")
            if self.notifications not in self.page.services:
                self.page.services.append(self.notifications)

    def refresh(self):
        if not self.closed and self.native:
            self.page.run_task(self.reconcile)

    async def reconcile(self):
        async with self.lock:
            if self.closed or not self.native:
                return
            try:
                state = await self.native.configure(android_rules(self.store))
                self.status_text = self.describe(state)
            except Exception as exc:
                self.status_text = f"Геонапоминания: {exc}"
                log.exception("Cannot reconcile native reminders")

    @staticmethod
    def describe(state):
        if state.get("error"):
            return f"Ошибка геозон: {state['error']}"
        if not state.get("enabled"):
            return "Геонапоминания выключены. Нажмите «Включить»."
        missing = []
        if not state.get("fine_location"):
            missing.append("точное местоположение")
        if not state.get("background_location"):
            missing.append("местоположение «Разрешать всегда»")
        if not state.get("notifications"):
            missing.append("уведомления")
        return "Разрешите: " + ", ".join(missing) if missing else "Геонапоминания включены"

    async def enable(self):
        if not self.native:
            raise RuntimeError("Геозоны доступны в новой Android-сборке Takt")
        state = await self.native.enable()
        await self.reconcile()
        return self.describe(state)

    def after_sync(self, result):
        if not self.android and not result.errors and not result.skipped:
            self.desktop.synced()
        self.refresh()

    def tick(self):
        if not self.android:
            self.desktop.check_once()

    def deliver(self, task: Task):
        if self.closed:
            raise RuntimeError("Приложение закрывается")
        if not self.notifications:
            # Time reminders on Android still use the existing UI; arrival reminders
            # bypass Python and are posted by ArrivalReceiver.
            self.app.notify(f"Напоминание: {task.title}")
            return

        async def send():
            allowed = await self.notifications.request_permissions()
            if not allowed:
                raise RuntimeError("Уведомления Takt запрещены в настройках ОС")
            ident = int(hashlib.sha256(task.id.encode()).hexdigest()[:7], 16)
            await self.notifications.show(ident, title=task.title, body="Напоминание Takt", payload=task.id)

        self.page.run_task(send).result(timeout=30)

    def close(self):
        # Deliberately keep native fences registered after the window/process closes.
        self.closed = True
