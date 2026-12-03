from __future__ import annotations

import flet as ft

from ..core.models import Place
from .helpers import dialog_width, dialog_height


def open_places(app):
    page, store = app.page, app.store
    entries = ft.Column(spacing=8)

    def rebuild():
        places = store.list_places()
        entries.controls = [ft.OutlinedButton(
            f"{p.name} · {'координаты заданы' if p.latitude is not None else 'без координат'}",
            on_click=lambda e, place=p: edit_place(app, place, rebuild)) for p in places]
        if not places:
            entries.controls.append(ft.Text("Сохранённых мест пока нет. Начните с «Дома»."))
        page.update()

    dialog = ft.AlertDialog(
        title=ft.Text("Сохранённые места"),
        content=ft.Container(width=dialog_width(page, 450), height=dialog_height(page, 450),
            content=ft.Column([
                ft.Text("Места и правила задач синхронизируются. Координаты нужны телефону; "
                        "ПК использует назначенное ему место.", size=12),
                entries,
                ft.FilledButton("Добавить место", on_click=lambda e: edit_place(
                    app, Place(id="home") if not store.get_place("home") else Place(name="Новое место"), rebuild)),
            ], scroll=ft.ScrollMode.AUTO)),
        actions=[ft.TextButton("Закрыть", on_click=lambda e: page.pop_dialog())])
    page.show_dialog(dialog)
    rebuild()


def edit_place(app, place, on_saved):
    page, store = app.page, app.store
    name = ft.TextField(label="Название места", value=place.name)
    lat = ft.TextField(label="Широта (−90…90)", value="" if place.latitude is None else str(place.latitude))
    lon = ft.TextField(label="Долгота (−180…180)", value="" if place.longitude is None else str(place.longitude))
    radius = ft.TextField(label="Радиус, м (100…10000)", value=str(place.radius_m))
    status = ft.Text("", size=12)

    async def current(e):
        try:
            status.value = "Определяем местоположение…"; page.update()
            p = await app.reminders.native.position()
            lat.value, lon.value = str(p["latitude"]), str(p["longitude"])
            status.value = f"Точность: около {round(p['accuracy'])} м. Проверьте радиус."
        except Exception as exc:
            status.value = str(exc)
        page.update()

    def save(e):
        try:
            candidate = Place(**{**place.__dict__, "name": (name.value or "").strip(),
                "latitude": float(lat.value.replace(",", ".")) if lat.value else None,
                "longitude": float(lon.value.replace(",", ".")) if lon.value else None,
                "radius_m": int(radius.value)})
            if not candidate.name:
                raise ValueError("Укажите название места")
            store.save_place(candidate)
        except (ValueError, TypeError) as exc:
            status.value = str(exc); page.update(); return
        page.pop_dialog(); on_saved(); app.refresh()

    def delete(e):
        store.delete_place(place.id)
        page.pop_dialog(); on_saved(); app.refresh()

    controls = [name, lat, lon, radius,
                ft.Text("Можно сохранить без координат для домашнего ПК. На телефоне "
                        "укажите координаты, находясь дома, и синхронизируйте.", size=12)]
    if app.reminders.native:
        controls.append(ft.OutlinedButton("Моё текущее местоположение", on_click=current))
    controls.append(status)
    actions = [ft.TextButton("Отмена", on_click=lambda e: page.pop_dialog()),
               ft.FilledButton("Сохранить", on_click=save)]
    if store.get_place(place.id):
        # Referencing rules stay visible and can be reassigned instead of disappearing.
        actions.insert(0, ft.TextButton("Удалить", on_click=delete))
    page.show_dialog(ft.AlertDialog(title=ft.Text("Место"),
        content=ft.Container(width=dialog_width(page, 440), height=dialog_height(page, 500),
                             content=ft.Column(controls, scroll=ft.ScrollMode.AUTO)), actions=actions))
