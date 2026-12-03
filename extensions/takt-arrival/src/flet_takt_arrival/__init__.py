import flet as ft


@ft.control("TaktArrival")
class TaktArrival(ft.Service):
    async def configure(self, rules: list[dict]):
        return await self._invoke_method("configure", {"rules": rules}, timeout=60)

    async def enable(self):
        return await self._invoke_method("enable", timeout=60)

    async def disable(self):
        return await self._invoke_method("disable", timeout=60)

    async def status(self):
        return await self._invoke_method("status", timeout=15)

    async def position(self):
        return await self._invoke_method("position", timeout=45)

    async def settings(self):
        return await self._invoke_method("settings", timeout=15)
