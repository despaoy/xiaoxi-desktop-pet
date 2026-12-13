"""Time-based motion policy. No window access, input contents or persistent history."""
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

    def __init__(self, clock=time.monotonic, rng=None):
        self.clock = clock
        self.rng = rng or random.Random()
        self.rate = 'normal'
        self.next_at = self._next(clock())
        self.last = {}
        self.block_until = self.ends = 0
        self.source = None
        self.away = False
        self.last_random = None
        self.pending = None

    def _next(self, now):
        return now + self.rng.uniform(*self.periods[self.rate])

    def _record(self, clip, source):
        now = self.clock()
        self.pending = (clip, now) if clip in CLIPS else None
        self.source = source
        self.ends = now + self.seconds[clip]
        self.block_until = self.ends + (5 if source == 'manual' else 12)
        self.next_at = self._next(self.ends)
        self.last[clip] = now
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
        if quiet or (self.source == 'auto' and not auto) or (self.source == 'event' and not linked):
            self.away = False
            self.next_at = max(self.next_at, now + 30)
            if self.source in ('auto', 'event'):
                self.source = self.pending = None
                return 'idle'
            return None
        if event is not None:
            clip = self.events.get(event)
            if not linked or not clip or now < self.block_until or idle >= 300:
                return None
            if now - self.last.get(clip, -1000) < 30:
                return None
            return self._record(clip, 'event')
        if not auto:
            self.away = False
            self.next_at = max(self.next_at, now + 30)
            return None
        if idle >= 300:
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
