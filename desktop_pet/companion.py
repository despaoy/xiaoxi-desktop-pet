"""Local dialogue selection and cooldowns."""
import json
import random
import time
from pathlib import Path


class Dialogue:
    def __init__(self, path, clock=time.monotonic):
        self.path = Path(path)
        self.clock = clock
        self.last_time = float('-inf')
        self.last_lines = {}
        self.reload()

    def reload(self):
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(data.get('events'), dict):
            raise ValueError('语言包缺少 events')
        for event, entry in data['events'].items():
            lines = entry.get('lines', [])
            if not lines or not all(isinstance(x,str) and x.strip() for x in lines):
                raise ValueError(f'语言包 {event} 的台词不能为空')
        action_lines = data.get('actions', {})
        if not isinstance(action_lines, dict):
            raise ValueError('动作台词必须为字典')
        for action, lines in action_lines.items():
            if not isinstance(lines, list) or not lines or not all(
                    isinstance(x, str) and x.strip() and len(x) <= 40 for x in lines):
                raise ValueError(f'动作 {action} 的台词不能为空，每句不超过40字')
        self.data = data

    def choose(self, event, force=False):
        entry = self.data['events'].get(event)
        if not entry:
            return None
        now = self.clock()
        cooldown = self.data.get('policy', {}).get('cooldown_seconds',20)
        if not force and now - self.last_time < cooldown:
            return None
        lines = entry['lines']
        candidates = [x for x in lines if x != self.last_lines.get(event)] or lines
        line = random.choice(candidates)
        self.last_lines[event] = line
        self.last_time = now
        return line
