"""Time-based motion policy. No window access, input contents or persistent history."""
from collections import deque
import math
import random
import time


# Action ID -> (menu text, playback time in milliseconds).
CLIPS = {'nod': ('轻轻点头', 1818), 'wave': ('挥手打招呼', 4000), 'think': ('想一想', 4438)}


class MotionSchedule:
    periods = {'low': (240, 420), 'normal': (100, 180), 'high': (45, 90)}
    weights = {'think': 3, 'nod': 2}
    cooldown = {'wave': 300, 'think': 150, 'nod': 90}
    events = {'success': 'nod', 'focus_end': 'nod', 'break_end': 'wave',
              'reminder': 'think', 'break': 'think', 'limit': 'think'}
    seconds = {'idle': 0, **{name: ms / 1000 for name, (_, ms) in CLIPS.items()}}

    external_presence = False
    event_cooldown = 30

    def __init__(self, clock=time.monotonic, rng=None):
        self.clock = clock
        self.rng = rng or random.Random()
        self.rate = 'normal'
        self.next_at = self._next(clock())
        self.last = {}
        self.conditions = {}
        self.history = deque(maxlen=6)
        self.block_until = self.ends = 0
        self.source = None
        self.transition = False
        self.away = False
        self.last_random = None
        self.pending = None

    def _next(self, now):
        return now + self.rng.uniform(*self.periods[self.rate])

    def _record(self, clip, source, transition=False):
        now = self.clock()
        self.pending = (clip, now) if clip != 'idle' else None
        self.source = source
        self.ends = now + self.seconds[clip]
        self.block_until = self.ends + (5 if source == 'manual' else 12)
        self.next_at = self._next(self.ends)
        self.last[clip] = now
        self.transition = transition
        return clip

    def playback_started(self, clip):
        # Only the current request may extend its playback window after decoding.
        if not self.pending or self.pending[0] != clip:
            return
        now = self.clock()
        delay = max(0, now - self.pending[1])
        self.pending = None
        self.ends += delay
        self.block_until += delay
        self.next_at += delay
        self.last[clip] = now

    def suspend(self):
        # Hidden time never counts as an absence or a missed random action.
        self.pending = self.source = None
        self.away = False
        self.next_at = max(self.next_at, self.clock() + 30)

    def manual(self, clip):
        return self._record(clip, 'manual')

    def note(self, event, reason):
        if event:
            self.history.appendleft((time.strftime('%H:%M:%S'), event, reason))

    def event_reason(self, event, state, idle, unlocked):
        if not unlocked:
            return '屏幕已锁定'
        if not state['visible']:
            return '角色不可见'
        for flag, reason in (('dnd', '免打扰'), ('focused', '专注中'), ('editing', '正在编辑')):
            if state[flag]:
                return reason
        if state.get('ambient_quiet') and event not in ('night', 'leisure'):
            return '陪伴静默中'
        prefs = state['preferences'] if isinstance(state['preferences'], dict) else {}
        if not prefs.get('responses', True):
            return '事件回应已关闭'
        if not prefs.get('actions', True) and event in ('return', 'work', 'leisure', 'night'):
            return '自动动作已关闭'
        clip = self.events.get(event)
        if not clip:
            return '未绑定动作'
        if self.conditions.get(event) and self.conditions[event] != state.get('activity'):
            return '当前应用类别不匹配'
        if idle >= 300:
            return '暂离中'
        wait = max(self.block_until, self.last.get(clip, -1000) + self.event_cooldown) - self.clock()
        if wait > 0:
            return f'动作冷却中，剩余 {math.ceil(wait)} 秒'
        return ''

    def decide(self, state, idle, unlocked, event=None):
        now = self.clock()
        prefs = state['preferences'] if isinstance(state['preferences'], dict) else {}
        rate = prefs.get('frequency', 'normal')
        if isinstance(rate, str) and rate in self.periods and rate != self.rate:
            self.rate = rate
            self.next_at = self._next(now)
        auto = prefs.get('actions', True)
        linked = prefs.get('responses', True)
        quiet = (not unlocked or not state['visible'] or state['focused']
                 or state['dnd'] or state['editing'])
        if now >= self.ends:
            self.source = None
        transition = event in ('night', 'leisure')
        if event is not None:
            reason = self.event_reason(event, state, idle, unlocked)
            self.note(event, reason or '已请求播放')
        if state.get('ambient_quiet') and not transition:
            if not quiet and self.source == 'event' and linked and self.transition:
                return None
            quiet = True
        if quiet or (self.source == 'auto' and not auto) or (self.source == 'event' and not linked):
            self.away = False
            self.next_at = max(self.next_at, now + 30)
            if self.source in ('auto', 'event'):
                self.source = self.pending = None
                return 'idle'
            return None
        if event is not None:
            if reason:
                return None
            return self._record(self.events[event], 'event', transition)
        if not auto:
            self.away = False
            self.next_at = max(self.next_at, now + 30)
            return None
        if not self.external_presence and idle >= 300:
            self.away = True
        returned = self.away and idle < 5
        if returned:
            self.away = False
            self.next_at = self._next(now)
        if idle >= 45 or state['notificationBusy'] or now < self.block_until:
            self.next_at = max(self.next_at, now + 15)
            return None
        if returned and now - self.last.get('wave', -1000) >= self.cooldown['wave']:
            return self._record('wave', 'auto')
        if now < self.next_at:
            return None
        options = [k for k in self.weights
                   if now - self.last.get(k, -1000) >= self.cooldown[k]]
        if not options:
            self.next_at = now + 20
            return None
        weights = [self.weights[k] * (0.2 if k == self.last_random else 1) for k in options]
        self.last_random = self.rng.choices(options, weights=weights, k=1)[0]
        return self._record(self.last_random, 'auto')
