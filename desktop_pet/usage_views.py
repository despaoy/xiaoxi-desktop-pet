"""One shared definition of screen apps for charts and the management panel."""
import os
import sys
from desktop_pet import apps, platform_win


def resolve_screen_entries(infos, overrides=None, self_pids=(), self_paths=()):
    entries = {}
    self_pids, self_paths = set(self_pids), set(self_paths)
    for info in infos:
        entry = apps.resolve_info(info, overrides, self_pids, self_paths)
        if not entry.hidden and not entry.self_process:
            entries[entry.id] = entry
    return list(entries.values())


def own_process_ids(app):
    pids = {os.getpid()}
    for attr in ('renderer', 'qt_hub_host'):
        host = getattr(app, attr, None)
        pid = getattr(getattr(host, 'process', None), 'pid', None)
        if pid:
            pids.add(pid)
    return pids


def own_executables():
    return {sys.executable} if getattr(sys, 'frozen', False) else set()


def current_screen_entries(app):
    return resolve_screen_entries(
        platform_win.visible_app_infos(), app.store.get('plugin.usage.categories', {}),
        own_process_ids(app), own_executables())


def screen_records(records, entries):
    """Keep today's/history seconds, include newly opened apps at zero seconds."""
    recorded = {record.id: record for record in records}
    selected = {}
    for entry in entries:
        selected[entry.id] = recorded.get(entry.id) or apps.UsageRecord(
            entry.id, entry.display, entry.category, 0)
    return sorted(selected.values(), key=lambda row: (-row.seconds, row.display.casefold()))
