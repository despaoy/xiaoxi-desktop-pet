"""Ephemeral desktop presence. No additional foreground-window access."""
import time

from desktop_pet import apps, platform_win

DEFAULTS = {'daylight': True, 'activity': True, 'welcome': True, 'minutes': 5,
            'start': 23 * 60, 'end': 6 * 60, 'quiet_apps': []}
THRESHOLDS = (5, 10, 15, 30)
PHASES = ((6, '深夜'), (9, '清晨'), (12, '上午'), (14, '午间'),
          (18, '下午'), (23, '晚间'), (24, '深夜'))


def valid_option(key, value):
    if not isinstance(key, str) or key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
        return False
    if key in ('start', 'end'):
        return 0 <= value < 1440
    if key == 'quiet_apps':
        return (len(value) <= 100 and all(isinstance(v, str) and 0 < len(v) <= 256 for v in value)
                and len(set(value)) == len(value))
    return key != 'minutes' or value in THRESHOLDS


class Presence:
    """Only settings persist. Transition events never queue across hidden periods."""

    def __init__(self, app, clock=time.monotonic):
        self.app = app
        self.clock = clock
        saved = app.store.get('pet.presence', {})
        self.options = dict(DEFAULTS)
        if isinstance(saved, dict):
            self.options.update((k, v) for k, v in saved.items() if valid_option(k, v))
        self.phase = ''
        self.minute = None
        self.last_event = float('-inf')
        self._reset()

    def _reset(self):
        self.activity = self.candidate = ''
        self.away = False
        self.since = 0
        self.next_sample = 0

    @property
    def scheduled(self):
        if self.minute is None or not self.options['daylight']:
            return False
        start, end = self.options['start'], self.options['end']
        return (self.minute - start) % 1440 < ((end - start) % 1440 or 1440)

    @property
    def quiet(self):
        return self.scheduled or (self.options['activity'] and self.activity in ('leisure', 'muted'))

    def _category(self):
        if not self.options['activity']:
            return 'off'
        plugin = self.app.plugins.plugins.get('usage')
        if plugin is None or not self.app.store.get('plugin.usage.enabled', True):
            return 'unavailable'
        key = plugin.last_app
        if not key:
            return 'neutral'
        overrides = self.app.store.get('plugin.usage.categories', {})
        entry = apps.resolve_key(key, overrides)
        if not entry.hidden:
            if entry.id in self.options['quiet_apps']:
                return 'muted'
            return {'dev': 'work', 'fun': 'leisure'}.get(entry.category, 'neutral')
        return 'neutral'

    def _transition(self, t):
        category = self._category()
        if category in ('off', 'unavailable', 'muted'):
            self.activity = self.candidate = category
            return None
        if category != self.candidate:
            self.candidate, self.since = category, t
        if category != self.activity and t - self.since >= 8:
            self.activity = category
            if category in ('work', 'leisure'):
                return category
        return None

    def tick(self, now):
        t = self.clock()
        if t < self.next_sample:
            return
        entering = self.minute is not None and not self.scheduled
        self.minute = now.hour * 60 + now.minute
        self.phase = next(label for end, label in PHASES if now.hour < end)
        if (self.app.pet_hidden or getattr(self.app, 'pet_occluded', False)
                or 'companion' not in self.app.plugins.plugins):
            self._reset()
            self.next_sample = t + 3
            return
        self.next_sample = t + 3
        if not any(self.options[k] for k in ('daylight', 'activity', 'welcome')):
            return
        if not platform_win.unlocked():
            self.candidate = self.activity = ''
            return

        idle = platform_win.idle_seconds()
        event = self._transition(t)
        if entering and self.scheduled:
            event = 'night'
        if self.options['welcome']:
            # GetLastInputInfo returns a large sentinel on Windows API failure.
            if idle == 999999:
                self.away = False
                return
            if idle >= self.options['minutes'] * 60:
                self.away = True
            elif self.away:
                self.away = False
                if idle < 10 and not self.quiet:
                    event = 'return'
        if (not event or idle >= 45 or t - self.last_event < 90
                or (self.scheduled and event != 'night') or self.activity == 'muted'):
            return
        prefs = self.app.store.get('pet.behavior', {})
        if isinstance(prefs, dict) and not prefs.get('actions', True):
            return
        self.last_event = t
        self.app.motion_event(event)

    def snapshot(self):
        status = {'work': '工作', 'leisure': '娱乐', 'neutral': '日常', 'muted': '指定应用',
                  'off': '感知已关闭', 'unavailable': '统计未开启'}
        label = status.get(self.activity, '日常')
        if self.away:
            label = '暂离'
        if self.quiet:
            reason = '当前应用已设为静默' if self.activity == 'muted' else '娱乐应用使用中'
            if self.scheduled:
                end = self.options['end']
                reason = '全天安静' if end == self.options['start'] else f'安静时段至 {end//60:02d}:{end%60:02d}'
            hint = reason + '，保留手动互动和定时提醒。'
        elif self.activity == 'work':
            hint = '工作中，保持轻量陪伴。'
        elif self.activity == 'unavailable':
            hint = '开启使用统计后，可根据应用分类切换陪伴状态。'
        else:
            hint = '应用分类稳定后再切换状态，短暂切窗不会触发动作。'
        return {'period': self.phase or '读取中',
                'activity': label, 'hint': hint, 'quiet': self.quiet,
                'options': dict(self.options)}

    def execute(self, command, payload):
        if command != 'presence.set' or not isinstance(payload, dict):
            raise ValueError('未知陪伴设置')
        key, value = payload.get('key'), payload.get('value')
        if not valid_option(key, value):
            raise ValueError('陪伴设置无效')
        updated = {**self.options, key: value}
        self.app.store.set('pet.presence', updated)
        self.options = updated
        if key == 'activity':
            self.activity = self.candidate = '' if value else 'off'
        if key in ('welcome', 'minutes'):
            self.away = False
        self.next_sample = 0
        return '陪伴设置已保存'

    def close(self):
        self._reset()
