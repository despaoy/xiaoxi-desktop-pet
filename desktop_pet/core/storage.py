from collections import Counter
import json
import sqlite3
from pathlib import Path


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.directory / 'companion.sqlite3')
        self.db.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS usage (day TEXT, app TEXT, seconds REAL NOT NULL, PRIMARY KEY(day, app))')
        self.db.execute('CREATE TABLE IF NOT EXISTS events (at TEXT, kind TEXT, value REAL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS usage_hours (day TEXT, hour INTEGER, seconds REAL NOT NULL, PRIMARY KEY(day, hour))')
        self.db.execute('CREATE INDEX IF NOT EXISTS events_kind_at ON events(kind, at)')
        self.db.commit()
        self._days = Counter()
        self._hours = Counter()
        self.usage_revision = 0

    def get(self, key, default=None):
        row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.write_batch({key: value})

    def write_batch(self, settings, events=()):
        """Commit related settings and event rows together, or change nothing.

        Serialize before opening the transaction. The sqlite context rolls back
        all statements on failure; callers update in-memory views only afterward.
        """
        rows = [(key, json.dumps(value, ensure_ascii=False)) for key, value in settings.items()]
        with self.db:
            if rows:
                self.db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)', rows)
            if events:
                self.db.executemany('INSERT INTO events VALUES (?,?,?)', events)

    def add_usage(self, day, app, seconds):
        self.add_usage_intervals(app, [(day, seconds)])

    def add_usage_intervals(self, app, intervals, *, hourly=False, defer=False):
        # Validate the entire interval (including both sides of midnight) first.
        daily, hours = Counter(), Counter()
        if hourly:
            from desktop_pet.apps import resolve_key
            visible = not resolve_key(app).hidden
            for day, hour, seconds in intervals:
                daily[day, app] += seconds
                if visible:
                    hours[day, hour] += seconds
        else:
            for day, seconds in intervals:
                daily[day, app] += seconds
        if defer:
            self._days.update(daily)
            self._hours.update(hours)
        else:
            self._write_usage(daily, hours)
        self.usage_revision += 1

    def _write_usage(self, daily, hours):
        with self.db:
            self.db.executemany(
                'INSERT INTO usage VALUES (?,?,?) ON CONFLICT(day,app) '
                'DO UPDATE SET seconds=seconds+excluded.seconds',
                ((*key, seconds) for key, seconds in daily.items()))
            if hours:
                self.db.executemany(
                    'INSERT INTO usage_hours VALUES (?,?,?) ON CONFLICT(day,hour) '
                    'DO UPDATE SET seconds=seconds+excluded.seconds',
                    ((*key, seconds) for key, seconds in hours.items()))

    def flush_usage(self):
        # Retain both counters on rollback so the next tick can retry exactly once.
        if self._days:
            self._write_usage(self._days, self._hours)
            self._days.clear()
            self._hours.clear()

    def _usage_rows(self, days):
        marks = ','.join('?' for _ in days)
        rows = self.db.execute(f'SELECT day,app,seconds FROM usage WHERE day IN ({marks})', days)
        pending = self._days.copy()
        for day, raw, seconds in rows:
            yield day, raw, seconds + pending.pop((day, raw), 0)
        for (day, raw), seconds in pending.items():
            if day in days:
                yield day, raw, seconds

    def usage_hours(self, days):
        days = tuple(days)
        if not days:
            return {}
        values = {}
        marks = ','.join('?' for _ in days)
        for day, hour, seconds in self.db.execute(
                f'SELECT day,hour,seconds FROM usage_hours WHERE day IN ({marks})', days):
            values.setdefault(day, [0.0] * 24)[hour] = seconds
        for (day, hour), seconds in self._hours.items():
            if day in days:
                values.setdefault(day, [0.0] * 24)[hour] += seconds
        return values

    def usage(self, day):
        return sorted(((raw, seconds) for _, raw, seconds in self._usage_rows((day,))),
                      key=lambda pair: -pair[1])

    def usage_records(self, day, include_hidden=False, overrides=None):
        """Group raw usage rows into canonical applications.

        New rows store an app id; old rows store exe names. Both are resolved
        on read, so history is preserved without a destructive migration.
        """
        return self.usage_days([day], include_hidden, overrides)[day]

    def usage_days(self, days, include_hidden=False, overrides=None):
        """One read for the requested days, resolving each raw key once per query."""
        from desktop_pet import apps
        days = tuple(days)
        if not days:
            return {}
        if overrides is None:
            overrides = self.get('plugin.usage.categories', {}) or {}
        values = {day: [] for day in days}
        entries = {}
        for day, raw, seconds in self._usage_rows(days):
            if raw not in entries:
                entries[raw] = apps.resolve_key(raw, overrides)
            values[day].append((entries[raw], seconds))
        return {day: self._group_records(rows, include_hidden) for day, rows in values.items()}

    @staticmethod
    def _group_records(rows, include_hidden):
        from desktop_pet import apps
        grouped = {}
        for entry, seconds in rows:
            if entry.hidden and not include_hidden:
                continue
            item = grouped.setdefault(entry.id, {
                'display': entry.display, 'category': entry.category,
                'seconds': 0.0, 'variants': 0,
                'hidden': entry.hidden, 'self': entry.self_process,
            })
            item['seconds'] += seconds
            item['variants'] += 1  # (day, app) is the primary key
        records = [
            apps.UsageRecord(key, value['display'], value['category'],
                             value['seconds'], variants=value['variants'],
                             hidden=value['hidden'], self_process=value['self'])
            for key, value in grouped.items()
        ]
        records.sort(key=lambda record: record.seconds, reverse=True)
        return records

    def usage_total(self, day):
        return sum(record.seconds for record in self.usage_records(day))

    def event(self, at, kind, value=1):
        self.write_batch({}, [(at, kind, value)])

    def event_sum(self, day, kind, *, through=None):
        # Use a half-open range so the (kind, at) index covers the full report period.
        from datetime import date, timedelta
        end = (date.fromisoformat(through or day) + timedelta(days=1)).isoformat()
        return self.db.execute(
            'SELECT COALESCE(SUM(value),0) FROM events WHERE kind=? AND at>=? AND at<?',
            (kind, day, end)).fetchone()[0]

    def close(self):
        self.flush_usage()
        self.db.close()
