"""Desktop services run on the app thread. Slow readers own their workers."""
from datetime import datetime
import logging

from .codex_status import CodexStatus
from .custom_motion import CustomMotion
from .daily_report import DailyReport
from .motion import CLIPS, MotionSchedule
from .presence import Presence
from .research import Research


GESTURES = {'pet_tap': '单击角色', 'pet_drop': '拖动松手', 'pet_flick': '快速甩动'}
EVENTS = {
    **GESTURES,
    'return': '离开后返回', 'work': '开始工作', 'leisure': '开始娱乐', 'night': '进入安静时段',
    'codex_done': 'Codex 完成', 'codex_wait': 'Codex 等待审批', 'codex_error': 'Codex 失败',
    'research_done': '训练完成', 'research_failed': '训练异常', 'research_stale': '日志停更',
    'focus_end': '专注结束', 'break_end': '休息结束', 'reminder': '定时提醒',
    'break': '休息提醒', 'limit': '应用限时', 'success': '完成事项',
}
CONDITIONS = {'': '不限应用', 'work': '仅工作应用', 'neutral': '仅日常应用'}
DELAYS = (15, 30, 60, 120)
DEFAULT = {**dict.fromkeys(GESTURES, ''), **MotionSchedule.events, 'return': 'wave', 'work': 'think',
               'leisure': '', 'night': '', 'codex_done': 'nod', 'codex_wait': 'wave',
               'codex_error': 'think', 'research_done': 'wave', 'research_failed': 'think',
               'research_stale': ''}


class MotionRules:
    key = 'pet.motion_rules'

    def __init__(self, app):
        self.app = app
        self.signature = None
        self.sync()

    def sync(self):
        self.index = self.app.custom.items
        clips = {**CLIPS, **self.app.custom.clips()}
        self.plugin = self.app.plugins.plugins.get('companion')
        motion = getattr(self.plugin, 'motion', None)
        if self.signature == (clips, motion):
            return
        saved = self.app.store.get(self.key, {})
        saved = saved if isinstance(saved, dict) else {}
        pool = saved.get('pool')
        bindings = saved.get('bindings')
        delay = saved.get('delay')
        self.clips = clips
        selected = pool if isinstance(pool, list) else MotionSchedule.weights
        self.pool = [k for k in clips if k in selected]
        self.bindings = DEFAULT.copy()
        if isinstance(bindings, dict):
            for k, v in bindings.items():
                if k in EVENTS:
                    self.bindings[k] = v if isinstance(v, str) and v in clips else ''
        conditions = saved.get('conditions')
        self.conditions = {k: v for k, v in conditions.items()
                           if k in EVENTS and isinstance(v, str) and v in CONDITIONS} if isinstance(conditions, dict) else {}
        self.delay = delay if type(delay) is int and delay in DELAYS else 30
        if motion:
            motion.external_presence = True
            motion.seconds = {'idle': 0, **{k: v[1]/1000 for k, v in clips.items()}}
            motion.conditions = self.conditions
            motion.events = self.bindings.copy()
            motion.weights = {k: MotionSchedule.weights.get(k, 2) for k in self.pool}
            motion.cooldown = {k: MotionSchedule.cooldown.get(k, 120) for k in clips}
            motion.event_cooldown = self.delay
        self.signature = clips, motion

    def tick(self, now):
        # CustomMotion replaces its index on import/delete. No need to rebuild
        # every clip descriptor on each idle tick.
        if self.index is not self.app.custom.items or self.plugin is not self.app.plugins.plugins.get('companion'):
            self.sync()

    def snapshot(self):
        motion = getattr(self.plugin, 'motion', None)
        return dict(history=list(motion.history) if motion else [], conditions=self.conditions,
                    pool=self.pool, bindings=self.bindings, delay=self.delay,
                    clips={k: v[0] for k, v in self.clips.items()}, available=bool(self.plugin))

    def play(self, clip):
        self.sync()
        if not self.plugin or clip not in self.clips:
            raise ValueError('动作不可用，请检查陪伴插件与动作库。')
        self.plugin.play(clip)
        return '播放 · ' + self.clips[clip][0]

    def execute(self, command, p):
        self.sync()
        clip, event = p.get('clip'), p.get('event')
        data = dict(conditions=self.conditions.copy(), pool=self.pool.copy(), bindings=self.bindings.copy(), delay=self.delay)
        valid = isinstance(clip, str) and clip in self.clips
        if command == 'rules.pool' and valid and type(p.get('enabled')) is bool:
            data['pool'] = [k for k in self.clips if (p['enabled'] if k == clip else k in self.pool)]
        elif command == 'rules.bind' and isinstance(event, str) and event in EVENTS and (valid or clip == ''):
            data['bindings'][event] = clip
        elif command == 'rules.condition' and isinstance(event, str) and event in EVENTS:
            condition = p.get('condition')
            if not isinstance(condition, str) or condition not in CONDITIONS:
                raise ValueError('请选择应用条件')
            data['conditions'][event] = condition
        elif command == 'rules.check' and isinstance(event, str) and event in EVENTS:
            if not self.plugin:
                raise ValueError('请先启用陪伴插件')
            reason = self.plugin.respond(event, check=True)
            return EVENTS[event] + ' · ' + (reason or '当前可触发')
        elif command == 'rules.delay' and type(p.get('seconds')) is int and p['seconds'] in DELAYS:
            data['delay'] = p['seconds']
        elif command == 'rules.preview' and isinstance(event, str) and event in EVENTS:
            return self.play(self.bindings[event])
        else:
            raise ValueError('无效的触发规则')
        self.app.store.set(self.key, data)
        self.signature = None
        self.sync()
        return '触发规则已保存'


class Workbench:
    def __init__(self, app):
        app.custom = CustomMotion(app)
        app.presence = Presence(app)
        self.rules = MotionRules(app)
        self.parts = dict(custom=app.custom, presence=app.presence, rules=self.rules,
                          research=Research(app), codex=CodexStatus(app), report=DailyReport(app))
        self.errors = {}

    def tick(self, now):
        for key, service in self.parts.items():
            try:
                if hasattr(service, 'tick'):
                    service.tick(now)
                self.errors.pop(key, None)
            except Exception:
                if key not in self.errors:
                    logging.exception('Workbench tick: %s', key)
                self.errors[key] = '服务更新异常，请检查应用日志。'

    def snapshot(self):
        result = {}
        errors = self.errors.copy()
        for key, service in self.parts.items():
            try:
                result[key] = service.snapshot()
            except Exception:
                logging.exception('Workbench snapshot: %s', key)
                errors[key] = '读取失败，请检查应用日志。'
        if 'report' in result and result['report'].get('period') == '0':
            activity = []
            if result.get('codex', {}).get('enabled'):
                today = result['report'].get('today')
                active = sum(datetime.fromtimestamp(r['at']).date().isoformat() == today
                             for r in result['codex']['rows'])
                activity.append(f'今日活跃 Codex 会话 {active}')
            jobs = result.get('research', {}).get('jobs', [])
            if jobs:
                done = sum(j['log'].get('status') == 'done' for j in jobs)
                activity.append(f'当前监控实验 {len(jobs)} 个，已完成 {done} 个')
            result['report'] = dict(result['report'], activity='  ·  '.join(activity))
        result['workbench_errors'] = errors
        return result

    def execute(self, command, payload):
        service = self.parts[command.partition('.')[0]]
        result = service.execute(command, payload)
        if command == 'custom.delete':
            self.rules.sync()
        return result

    def close(self):
        for key, service in self.parts.items():
            if hasattr(service, 'close'):
                try:
                    service.close()
                except Exception:
                    logging.exception('Workbench close: %s', key)
