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
        self.db.commit()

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
            self.db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)', rows)
            self.db.executemany('INSERT INTO events VALUES (?,?,?)', events)

    def add_usage(self, day, app, seconds):
        self.add_usage_intervals(app, [(day, seconds)])

    def add_usage_intervals(self, app, intervals):
        # Both sides of a midnight crossing commit together, even on disk errors.
        with self.db:
            self.db.executemany(
                'INSERT INTO usage VALUES (?,?,?) ON CONFLICT(day,app) '
                'DO UPDATE SET seconds=seconds+excluded.seconds',
                ((day, app, seconds) for day, seconds in intervals))

    def usage(self, day):
        return self.db.execute('SELECT app,seconds FROM usage WHERE day=? ORDER BY seconds DESC', (day,)).fetchall()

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
        placeholders = ','.join('?' for _ in days)
        rows = self.db.execute(
            f'SELECT day,app,seconds FROM usage WHERE day IN ({placeholders}) '
            'ORDER BY day,seconds DESC', days)
        for day, raw, seconds in rows:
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
        self.db.execute('INSERT INTO events VALUES (?,?,?)', (at, kind, value))
        self.db.commit()

    def event_sum(self, day, kind):
        return self.db.execute('SELECT COALESCE(SUM(value),0) FROM events WHERE substr(at,1,10)=? AND kind=?', (day, kind)).fetchone()[0]

    def close(self):
        self.db.close()
