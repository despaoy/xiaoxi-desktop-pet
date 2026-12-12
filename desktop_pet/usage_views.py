"""One shared definition of screen apps for charts and the management panel."""
import os
import sys
from desktop_pet import apps, platform_win


def resolve_screen_entries(infos, overrides=None, self_pids=(), self_paths=()):
    entries = {}
    for info in infos:
        entry = apps.resolve_info(info, overrides or {}, set(self_pids), set(self_paths))
        if not entry.hidden and not entry.self_process:
            entries[entry.id] = entry
    return list(entries.values())


def current_screen_entries(app):
    pids = {os.getpid()}
    renderer = getattr(getattr(app, 'renderer', None), 'process', None)
    if renderer and getattr(renderer, 'pid', None):
        pids.add(renderer.pid)
    hub = getattr(getattr(app, 'qt_hub_host', None), 'process', None)
    if hub and getattr(hub, 'pid', None):
        pids.add(hub.pid)
    return resolve_screen_entries(
        platform_win.visible_app_infos(), app.store.get('plugin.usage.categories', {}) or {},
        pids, {sys.executable} if getattr(sys, 'frozen', False) else set())


def screen_records(records, entries):
    """Keep today's/history seconds, include newly opened apps at zero seconds."""
    recorded = {record.id: record for record in records}
    selected = {}
    for entry in entries:
        selected[entry.id] = recorded.get(entry.id) or apps.UsageRecord(
            entry.id, entry.display, entry.category, 0)
    return sorted(selected.values(), key=lambda row: (-row.seconds, row.display.casefold()))
