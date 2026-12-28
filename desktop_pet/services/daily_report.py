"""Bounded, read-only summaries over the existing local tracking data."""
from collections import Counter
from datetime import date, timedelta
import math
import time


class DailyReport:
    def __init__(self, app, today=date.today, clock=time.monotonic):
        self.store = app.store
        self.today, self.clock = today, clock
        self.period = '0'
        self._cached = None
        self._expires = 0

    def execute(self, command, payload):
        period = payload.get('period') if isinstance(payload, dict) else None
        if command != 'report.select' or period not in ('week', '0', '1', '2', '3', '4', '5', '6'):
            raise ValueError('请选择近七天内的日期')
        self.period = period
        self._cached = None
        return '报告已切换'

    def snapshot(self):
        today = self.today()
        now = self.clock()
        if self._cached and self._cached['today'] == today.isoformat() and now < self._expires:
            return self._cached
        dates = [(today - timedelta(days=n)).isoformat() for n in range(7)]
        days = dates[::-1] if self.period == 'week' else [dates[int(self.period)]]
        data = {'today': dates[0], 'dates': dates, 'period': self.period,
                'range': days[0] if len(days) == 1 else f'{days[0]} 至 {days[-1]}'}
        try:
            data.update(self._aggregate(days, dates))
        except Exception as exc:
            # A report failure must not block access to the rest of the hub.
            data['error'] = f'报告读取失败（{type(exc).__name__}），稍后自动重试。'
        self._expires = now + 5
        self._cached = data
        return data

    def _aggregate(self, days, dates):
        categories, totals = Counter(), Counter()
        names = {}
        records = self.store.usage_days(dates)
        daily = {day: sum(row.seconds for row in rows) for day, rows in records.items()}
        for day in days:
            rows = records[day]
            for row in rows:
                if not math.isfinite(row.seconds) or row.seconds < 0:
                    raise ValueError('使用时长无效')
                if row.seconds > 0:
                    totals[row.id] += row.seconds
                    categories[row.label] += row.seconds
                    names[row.id] = row.display
        focus = self.store.event_sum(days[0], 'focus_planned_minutes', through=days[-1])
        seconds = sum(totals.values())
        if not math.isfinite(focus) or focus < 0 or not math.isfinite(seconds):
            raise ValueError('报告时长无效')
        todos = self.store.get('plugin.productivity.todos', [])
        done = sum(1 for todo in todos if (todo.get('completed') or '')[:10] in days)
        # Older databases only retained daily totals. Never spread them across hours.
        hours = self.store.usage_hours(dates)
        bins = [sum(values) for values in zip(*(hours[day] for day in days if day in hours))]
        compare = None
        if self.period == '0' and all(day in hours and math.isclose(
                sum(hours[day]), daily[day], abs_tol=0.01) for day in dates[:2]):
            hour = time.localtime().tm_hour
            current, prior = (sum(hours[day][:hour]) for day in dates[:2])
            if current and prior:
                compare = {'hour': hour, 'delta': current - prior}
        return {
            'trend': [daily[day] for day in reversed(dates)],
            'hours': bins,
            'compare': compare,
            'seconds': seconds,
            'focus_minutes': focus,
            'completed': done,
            'categories': [{'label': label, 'seconds': seconds}
                           for label, seconds in categories.most_common()],
            'top': [{'name': names[key], 'seconds': seconds}
                    for key, seconds in totals.most_common(5)]
        }
