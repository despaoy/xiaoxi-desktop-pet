"""Single persisted timer state machine, independent of plugin and GUI.

Existing timer JSON remains readable. A persisted revision invalidates actions
from older completion notifications, including across a stop or restart.
"""
from datetime import datetime, timedelta
import math


DEFAULTS = {'focus': 25, 'break': 5, 'focus_presets': [15, 25, 45, 60],
            'break_presets': [5, 10, 15, 20]}


def valid_option(key, value):
    if key not in DEFAULTS:
        return False
    limit = 240 if key.startswith('focus') else 60
    if key.endswith('_presets'):
        if not isinstance(value, list) or len(value) != 4:
            return False
        return all(type(n) is int and 1 <= n <= limit for n in value) and len(set(value)) == 4
    return type(value) is int and 1 <= value <= limit


class TimerService:
    OPTIONS = 'plugin.productivity.timer_options'
    KEY = 'plugin.productivity.timer'
    REVISION = 'plugin.productivity.timer_revision'

    def __init__(self, store, set_focused, clock=datetime.now):
        self.store, self.set_focused, self.clock = store, set_focused, clock

    @property
    def current(self):
        return self.store.get(self.KEY)

    @property
    def revision(self):
        return self.store.get(self.REVISION, 0)

    @classmethod
    def read_options(cls, store):
        saved = store.get(cls.OPTIONS, {})
        if not isinstance(saved, dict):
            saved = {}
        result = {}
        for key, default in DEFAULTS.items():
            value = saved.get(key)
            if not valid_option(key, value):
                value = default
            result[key] = value.copy() if isinstance(value, list) else value
        return result

    @property
    def options(self):
        return self.read_options(self.store)

    def configure(self, options):
        if not options or not all(valid_option(k, v) for k, v in options.items()):
            raise ValueError('专注 1–240 分钟，休息 1–60 分钟。每组快捷时长需四个不同的整数。')
        self.store.set(self.OPTIONS, {**self.options, **options})

    def _write(self, timer, events=(), defaults=None):
        focused = bool(timer and timer['kind'] == '专注' and not timer.get('paused'))
        updates = {self.REVISION: self.revision + 1, self.KEY: timer, 'focused': focused}
        if defaults is not None:
            updates[self.OPTIONS] = defaults
        self.store.write_batch(updates, events)
        # Synchronize legacy hosts only after the durable transition succeeds.
        self.set_focused(focused)

    def start(self, minutes, kind='专注', expected_revision=None):
        key = 'break' if kind == '休息' else 'focus'
        if not valid_option(key, minutes):
            raise ValueError('休息时长应为 1–60 分钟' if key == 'break' else '专注时长应为 1–240 分钟')
        if self.current:
            raise ValueError('已有计时在运行，请先结束当前计时')
        if expected_revision is not None and expected_revision != self.revision:
            raise ValueError('这条计时提醒已过期，请从小屋开始新的计时')
        now = self.clock()
        timer = {'kind': kind, 'start': now.isoformat(),
                 'due': (now + timedelta(minutes=minutes)).isoformat(), 'minutes': minutes}
        self._write(timer, defaults={**self.options, key: minutes})
        return timer

    def adjust(self, delta, expected_revision=None):
        if type(delta) is not int or delta not in (-5, 5):
            raise ValueError('每次可调整 5 分钟')
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision != self.revision):
            raise ValueError('计时已发生变化，请确认后再操作')
        timer = self.current
        if not timer:
            raise ValueError('当前没有计时')
        # Move both the deadline and the planned total. Elapsed active time stays unchanged.
        paused = timer.get('paused')
        if paused:
            remaining = timer['remaining']
        else:
            due = datetime.fromisoformat(timer['due'])
            remaining = (due - self.clock()).total_seconds()
        if not math.isfinite(remaining) or remaining <= 0:
            raise ValueError('本轮计时已到期')
        if remaining + delta * 60 <= 0 or timer['minutes'] + delta <= 0:
            raise ValueError('剩余时间不足，请直接结束本轮')
        if timer['minutes'] + delta > 240:
            raise ValueError('本轮总时长不能超过 240 分钟')
        timer['minutes'] += delta
        if paused:
            timer['remaining'] += delta * 60
        else:
            timer['due'] = (due + timedelta(minutes=delta)).isoformat()
        self._write(timer)
        return timer

    def toggle_pause(self):
        timer = self.current
        if not timer:
            raise ValueError('当前没有计时')
        now = self.clock()
        if timer.get('paused'):
            timer['due'] = (now + timedelta(seconds=timer['remaining'])).isoformat()
            timer['paused'] = False
        else:
            timer['remaining'] = max(0, (datetime.fromisoformat(timer['due']) - now).total_seconds())
            timer['paused'] = True
        self._write(timer)
        return timer

    def stop(self):
        self._write(None)

    def complete_due(self, now=None):
        timer = self.current
        if not timer or timer.get('paused') or (now or self.clock()) < datetime.fromisoformat(timer['due']):
            return None
        events = [(timer['due'], 'focus_planned_minutes', timer['minutes'])] if timer['kind'] == '专注' else []
        self._write(None, events)
        return timer, self.revision
