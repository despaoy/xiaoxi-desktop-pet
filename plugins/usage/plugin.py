from datetime import datetime, timedelta
import time
from desktop_pet import apps, platform_win
from desktop_pet.ui import duration
from desktop_pet.usage_views import own_executables, own_process_ids


def split_interval(start, end):
    while start < end:
        boundary = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        stop = min(end, boundary)
        yield start.date().isoformat(), start.hour, (stop-start).total_seconds()
        start = stop


class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.last_mono = time.monotonic()
        self._flush_at = self.last_mono + 15
        self._limit_state = None
        self.last_wall = datetime.now()
        self.last_app = None
        self.continuous = 0
        saved = ctx.get('limit_alerts', {})
        self.alerted = set()
        if isinstance(saved, dict) and isinstance(saved.get('day'), str) and isinstance(saved.get('apps'), list):
            self.alerted = {(saved['day'], key) for key in saved['apps'] if isinstance(key, str)}
        self.ctx.add_action('今日应用排行', lambda: ctx.app.show_usage_dashboard(), action_id='usage.today')

    def _self_pids(self):
        return own_process_ids(self.ctx.app)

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
                    info, self._overrides(), self._self_pids(), own_executables())
            else:
                name = platform_win.foreground_app()
                entry = apps.resolve_key(name, self._overrides()) if name else None
            if entry and not entry.self_process:
                current = entry.id
        # Charge only the previous foreground interval. Advance the clock before
        # flushing so a failed commit cannot make a retry duplicate the sample.
        store = self.ctx.app.store
        previous, start = self.last_app, self.last_wall
        self.last_app, self.last_wall, self.last_mono = current, now, mono
        seconds = (now - start).total_seconds()
        measured = current and previous and 0 < elapsed < 5 and seconds > 0 and abs(seconds - elapsed) < 2
        if measured:
            store.add_usage_intervals(previous, split_interval(start, now), hourly=True, defer=True)
            self.continuous += elapsed
        else:
            self.continuous = 0
        if current != previous or start.date() != now.date() or mono >= self._flush_at or not active:
            store.flush_usage()
            self._flush_at = mono + 15
        if not active:
            return
        threshold = self.ctx.get('break_minutes', 50) * 60
        if threshold > 0 and self.continuous >= threshold:
            self.continuous = 0
            self.ctx.notify('休息一下吧', '已经连续使用电脑 ' + duration(threshold) + '。', [('稍后 5 分钟', self.snooze)])
        self._check_limits(now.date().isoformat(), previous if measured else None, seconds)

    def _check_limits(self, day, charged, seconds):
        store = self.ctx.app.store
        limits = {k: v for k, v in self._limits_by_id().items()
                  if v > 0 and (day, k) not in self.alerted}
        if not limits:
            self._limit_state = None
            return
        # Rebuild grouped totals only on a day/config change, external write or
        # failed notification. Regular ticks can only advance one application.
        revision = store.usage_revision
        if self._limit_state != (day, limits, revision - int(charged is not None)):
            self._totals = {row.id: row.seconds for row in store.usage_records(day, include_hidden=True)
                            if row.id in limits}
        elif charged in limits:
            self._totals[charged] = self._totals.get(charged, 0) + seconds
        self._limit_state = (day, limits, revision)
        reached = {k for k, v in limits.items() if self._totals.get(k, 0) >= v * 60}
        if reached:
            self._limit_state = None
            store.flush_usage()
            alerts = [('应用使用提醒', f'{apps.resolve_key(k).display} 今日已使用 {int(self._totals[k] // 60)} 分钟。', None)
                      for k in sorted(reached)]
            sent = reached | {app for date, app in self.alerted if date == day}
            self.ctx.app.notify_batch(alerts, {
                'plugin.usage.limit_alerts': {'day': day, 'apps': sorted(sent)}})
            self.alerted = {(day, app) for app in sent}

    def shutdown(self):
        self.ctx.app.store.flush_usage()

    def snooze(self):
        timer = self.ctx.app.plugins.plugins.get('productivity')
        if timer:
            timer.add_reminder('休息一下', 5)
