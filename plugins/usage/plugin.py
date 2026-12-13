from datetime import datetime, timedelta
import os
import sys
import time
from desktop_pet import apps, platform_win
from desktop_pet.ui import duration


def split_interval(start, end):
    while start < end:
        midnight = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        stop = min(end, midnight)
        yield start.date().isoformat(), (stop-start).total_seconds()
        start = stop


class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.last_mono = time.monotonic()
        self.last_wall = datetime.now()
        self.last_app = None
        self.continuous = 0
        saved = ctx.get('limit_alerts', {})
        self.alerted = set()
        if isinstance(saved, dict) and isinstance(saved.get('apps'), list):
            self.alerted = {(saved.get('day'), key) for key in saved['apps']
                            if isinstance(key, str) and isinstance(saved.get('day'), str)}
        self.ctx.add_action('今日应用排行', lambda: ctx.app.show_usage_dashboard(), action_id='usage.today')

    def _self_pids(self):
        pids = {os.getpid()}
        renderer = getattr(self.ctx.app, 'renderer', None)
        process = getattr(renderer, 'process', None)
        pid = getattr(process, 'pid', None)
        if pid:
            pids.add(pid)
        hub = getattr(self.ctx.app, 'qt_hub_host', None)
        hub_pid = getattr(getattr(hub, 'process', None), 'pid', None)
        if hub_pid:
            pids.add(hub_pid)
        return pids

    def _self_paths(self):
        return {sys.executable} if getattr(sys, 'frozen', False) else set()

    def _overrides(self):
        return self.ctx.get('categories', {}) or {}

    def _limits_by_id(self):
        limits = self.ctx.get('limits', {}) or {}
        if not limits:
            return {}
        overrides = self._overrides()
        result = {}
        for key, value in limits.items():
            entry = apps.resolve_key(key, overrides)
            result[entry.id] = max(result.get(entry.id, 0), value or 0)
        return result

    def set_limit(self, key, minutes):
        # Old versions stored executable aliases. Replace the entire alias group.
        limits = self._limits_by_id()
        if limits.get(key, 0) == minutes:
            return
        if minutes:
            limits[key] = minutes
        else:
            limits.pop(key, None)
        day = datetime.now().date().isoformat()
        keep = sorted(app for date, app in self.alerted if date == day and app != key)
        self.ctx.app.store.write_batch({
            'plugin.usage.limits': limits,
            'plugin.usage.limit_alerts': {'day': day, 'apps': keep},
        })
        self.alerted = {(day, app) for app in keep}

    def tick(self, now):
        mono = time.monotonic()
        elapsed = mono - self.last_mono
        active = (self.ctx.get('enabled', True) and platform_win.unlocked() and
                  platform_win.idle_seconds() < self.ctx.get('idle_minutes', 3) * 60)
        current = None
        if active:
            info = platform_win.foreground_app_info()
            if info is not None:
                entry = apps.resolve_info(
                    info, self._overrides(), self._self_pids(), self._self_paths())
                if not entry.self_process:
                    current = entry.id
            else:
                name = platform_win.foreground_app()
                if name:
                    entry = apps.resolve_key(name, self._overrides())
                    if not entry.self_process:
                        current = entry.id
        # Ignore suspend, clock changes, and idle boundaries. Polling error <= 1 second.
        if current and self.last_app and 0 < elapsed < 5 and abs((now-self.last_wall).total_seconds()-elapsed) < 2:
            self.ctx.app.store.add_usage_intervals(
                self.last_app, split_interval(self.last_wall, now))
            self.continuous += elapsed
        else:
            self.continuous = 0
        self.last_app, self.last_wall, self.last_mono = current, now, mono
        if not active:
            return
        threshold = self.ctx.get('break_minutes', 50) * 60
        if threshold > 0 and self.continuous >= threshold:
            self.continuous = 0
            self.ctx.notify('休息一下吧', '已经连续使用电脑 ' + duration(threshold) + '。', [('稍后 5 分钟', self.snooze)])
        day = now.date().isoformat()
        limits = self._limits_by_id()
        if not any(minutes > 0 and (day, app) not in self.alerted for app, minutes in limits.items()):
            return
        alerts = []
        sent = {app for date, app in self.alerted if date == day}
        for record in self.ctx.app.store.usage_records(day, include_hidden=True):
            limit = limits.get(record.id, 0)
            if limit > 0 and record.seconds >= limit * 60 and record.id not in sent:
                alerts.append(('应用使用提醒', f'{record.display} 今日已使用 {int(record.seconds // 60)} 分钟。', None))
                sent.add(record.id)
        if alerts:
            self.ctx.app.notify_batch(alerts, {
                'plugin.usage.limit_alerts': {'day': day, 'apps': sorted(sent)}})
            self.alerted = {(day, app) for app in sent}

    def snooze(self):
        timer = self.ctx.app.plugins.plugins.get('productivity')
        if timer:
            timer.add_reminder('休息一下', 5)
