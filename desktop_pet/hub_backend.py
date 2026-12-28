"""Allowlisted Qt-hub adapter. All persistence and actions run on the main Qt thread.

The Qt process only receives plain snapshots. It cannot access arbitrary store
keys, import plugins, execute Python, or create its own timer/database state.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import math
import os
import re
import tempfile
import uuid

from desktop_pet import platform_win, apps
from desktop_pet.services.timer import TimerService
from desktop_pet.windowing import pet_margins
from desktop_pet.usage_views import current_screen_entries, screen_records
from desktop_pet.reminders import REPEAT_LABELS, next_due, repeat_kind
from desktop_pet.shortcut_links import scene_ids


DESKTOP_OPTIONS = ('snap', 'fullscreen', 'smooth', 'passthrough')


class HubBackend:
    def __init__(self, app):
        self.app = app
        self.days = 1

    def plugin(self, key):
        plugin = self.app.plugins.plugins.get(key)
        if plugin is None:
            raise ValueError('此功能插件未运行，请在设置中检查并重启。')
        return plugin

    @staticmethod
    def text(value, name='内容', maximum=300):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise ValueError(f'{name}须为 1–{maximum} 个字符')
        return value.strip()

    @staticmethod
    def number(value, lower, upper):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError(f'数值须在 {lower}–{upper} 之间')
        return value

    @staticmethod
    def boolean(value):
        if not isinstance(value, bool):
            raise ValueError('开关值必须为 true 或 false')
        return value

    def _row(self, rows, value):
        key = self.text(value, '标识', 200)
        row = next((row for row in rows if row.get('id') == key), None)
        if row is None:
            raise ValueError('记录已被删除或更新，请刷新后重试。')
        return row

    def _usage(self):
        store = self.app.store
        scope = store.get('usage.view', 'all')
        result = {'days': self.days, 'scope': scope, 'enabled': store.get('plugin.usage.enabled', True),
                  'total': 0, 'daily': [], 'records': [], 'categories': [], 'error': None,
                  'break_minutes': store.get('plugin.usage.break_minutes', 50),
                  'category_choices': [{'id': key, 'label': label} for key, label in apps.CATEGORY_LABELS.items()]}
        try:
            totals, groups = {}, {}
            plugin = self.app.plugins.plugins.get('usage')
            limits = plugin._limits_by_id() if plugin else {}
            entries = current_screen_entries(self.app) if scope == 'screen' else None
            today = datetime.now().date()
            days = [(today - timedelta(days=offset)).isoformat()
                    for offset in reversed(range(self.days))]
            for day, records in store.usage_days(days).items():
                rows = screen_records(records, entries) if entries is not None else records
                result['daily'].append({'day': day, 'seconds': sum(r.seconds for r in rows)})
                for row in rows:
                    item = totals.setdefault(row.id, {'id': row.id, 'display': row.display,
                        'category': row.label, 'seconds': 0, 'limit': limits.get(row.id, 0)})
                    item['seconds'] += row.seconds
            result['records'] = sorted(totals.values(), key=lambda r: -r['seconds'])
            result['total'] = sum(r['seconds'] for r in result['records'])
            for item in result['records']:
                groups[item['category']] = groups.get(item['category'], 0) + item['seconds']
            result['categories'] = [{'name': name, 'seconds': seconds} for name, seconds in sorted(groups.items(), key=lambda pair: -pair[1])]
        except Exception as exc:
            result.update(error=f'读取统计失败：{type(exc).__name__}: {exc}', total=None)
        return result

    def snapshot(self):
        app, store = self.app, self.app.store
        actions = []
        for action in app.registry.items.values():
            try:
                enabled = bool(app.registry.available(action))
                title = str(action.title)
            except Exception:
                enabled, title = False, str(action.id)
            actions.append({'id': action.id, 'title': title, 'category': action.category, 'enabled': enabled})
        hotkey = getattr(app, 'hotkey', None)
        disabled = store.get('disabled_plugins', [])
        plugins = [{**record, 'enabled': record['id'] not in disabled} for record in app.plugins.records]
        data = getattr(getattr(app, 'dialogue', None), 'data', {})
        try:
            startup = platform_win.startup_enabled()
        except Exception:
            startup = None
        now = datetime.now()
        today = now.date().isoformat()
        todos = store.get('plugin.productivity.todos', [])
        value = {
            'version': 1, 'now': now.isoformat(),
            'timer': store.get('plugin.productivity.timer'),
            'timer_options': TimerService.read_options(store),
            'timer_revision': store.get('plugin.productivity.timer_revision', 0),
            'focused': bool(app.focused), 'dnd': bool(store.get('dnd', False)),
            'todos': todos,
            'reminders': store.get('plugin.productivity.reminders', []),
            'shortcuts': store.get('plugin.shortcuts.items', []),
            'actions': actions, 'favorites': app.favorite_ids(), 'usage': self._usage(),
            'settings': {'behavior': store.get('pet.behavior', {}),
                         'speech': store.get('companion.speech', True),
                         'drag_mode': store.get('pet.drag_mode', 'free'),
                         'desktop': {k: store.get('pet.' + k, True) for k in DESKTOP_OPTIONS},
                         'pet_visible': not app.pet_hidden, 'scale': getattr(app, 'renderer_scale', .8),
                         'double_click': store.get('navigation.double_click', 'companion.wave'),
                         'favorite_hotkeys': store.get('navigation.favorite_hotkeys', False),
                         'startup': startup, 'renderer_mode': bool(getattr(app, 'renderer_mode', False)),
                         'hotkey_registered': bool(getattr(hotkey, 'registered', False)),
                         'favorite_hotkeys_active': bool(getattr(hotkey, 'favorite_hotkeys', False)),
                         'favorite_registered': list(getattr(hotkey, 'favorite_registered', ()))},
            'plugins': plugins, 'history': list(getattr(app, 'history', [])),
            'summary': {'focus_minutes': store.event_sum(today, 'focus_planned_minutes'),
                        'completed_todos': sum(1 for row in todos if (row.get('completed') or '').startswith(today))},
            'language': {'events': {key: value.get('lines', []) for key, value in data.get('events', {}).items()},
                         'actions': data.get('actions', {})},
        }
        if getattr(app, 'workbench', None):
            value.update(app.workbench.snapshot())
        # Assert the adapter never leaks callback/widget objects into IPC.
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))

    def execute(self, command, payload=None):
        if not isinstance(command, str) or not isinstance(payload, (dict, type(None))):
            raise ValueError('无效操作格式')
        p = payload or {}
        app, store = self.app, self.app.store
        if getattr(app, 'workbench', None) and command.partition('.')[0] in app.workbench.parts:
            return app.workbench.execute(command, p)
        if 'timer_revision' in p and (command.startswith('timer.') or
                (command == 'action.invoke' and p.get('id') in ('productivity.focus', 'productivity.stop'))):
            revision = p['timer_revision']
            if type(revision) is not int or revision != store.get('plugin.productivity.timer_revision', 0):
                raise ValueError('计时已发生变化，请确认当前状态后再操作')
        if command == 'action.invoke':
            return app.registry.invoke(self.text(p.get('id'), '操作', 200))
        if command.startswith('timer.'):
            return self._timer_command(command, p)
        if command.startswith('todo.'):
            return self._todo_command(command, p)
        if command.startswith('reminder.'):
            return self._reminder_command(command, p)
        if command.startswith('shortcut.'):
            return self._shortcut_command(command, p)
        if command.startswith('usage.'):
            return self._usage_command(command, p)
        if command.startswith('settings.'):
            return self._settings(command, p)
        if command == 'plugin.enabled':
            key = self.text(p.get('id'), '插件', 100)
            if key not in {r['id'] for r in app.plugins.records}:
                raise ValueError('未知插件')
            disabled = set(store.get('disabled_plugins', []))
            if self.boolean(p.get('enabled')):
                disabled.discard(key)
            else:
                disabled.add(key)
            store.set('disabled_plugins', sorted(disabled))
            return '插件设置已保存，重启后生效'
        if command in ('language.save', 'language.preview'):
            self.plugin('companion')
            kind, key = p.get('kind'), p.get('key')
            if kind not in ('events', 'actions') or key not in app.dialogue.data.get(kind, {}):
                raise ValueError('未知台词分类')
            if command == 'language.preview':
                # Editing previews must not influence adaptive menu recommendations.
                if kind == 'actions':
                    raise ValueError('旧版动作已移除。')
                return app.react(key, force=True)
            lines = p.get('lines')
            if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
                raise ValueError('请保留 1–100 条台词')
            limit = 40 if kind == 'actions' else 120
            lines = [self.text(line, '台词', limit) for line in lines]
            data = deepcopy(app.dialogue.data)
            if kind == 'actions':
                data[kind][key] = lines
            else:
                data[kind][key]['lines'] = lines
            path = store.directory / 'language-zh-CN.json'
            fd, temporary = tempfile.mkstemp(prefix='.language-', suffix='.json', dir=store.directory)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    json.dump(data, stream, ensure_ascii=False, indent=2)
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            app.dialogue.path = path
            app.dialogue.reload()
            return '台词已保存'
        if command == 'command.run':
            return app.plugins.command(self.text(p.get('text'), '指令', 1000))
        if command == 'data.open':
            return platform_win.open_target(store.directory)
        if command == 'plugins.open':
            return platform_win.open_target(app.resource('plugins'))
        if command == 'app.exit':
            # Deferred so the transport can acknowledge before it is closed.
            app.scheduler.call_later(100, app.close)
            return '正在退出'
        if command == 'window.editing':
            app.qt_hub_editing = self.boolean(p.get('editing'))
            return None
        if command == 'window.close':
            app.close_hub()
            return None
        raise ValueError('不支持的操作：' + command)

    def _timer_command(self, command, p):
        app = self.app
        plugin = self.plugin('productivity')
        used_focus = False
        if command == 'timer.configure':
            plugin.timer.configure({k: v for k, v in p.items() if k != 'timer_revision'})
            return '常用时长已保存'
        if command == 'timer.adjust':
            plugin.timer.adjust(p.get('delta'), p.get('timer_revision'))
            return '本轮时长已调整'
        if command == 'timer.start':
            plugin.start_focus(p.get('minutes', plugin.timer.options['focus']))
            used_focus = True
        elif command in ('timer.pause', 'timer.resume'):
            timer = plugin.timer.current
            if not timer:
                raise ValueError('当前没有计时')
            # Intent, not blind toggle: repeat clicks must not undo themselves.
            desired = command == 'timer.pause'
            if bool(timer.get('paused')) != desired:
                plugin.toggle_pause()
                used_focus = True
        elif command == 'timer.stop':
            plugin.stop_focus()
        elif command == 'timer.break':
            plugin.start_break(minutes=self.number(p.get('minutes', plugin.timer.options['break']), 1, 60))
        else:
            raise ValueError('未知计时操作')
        if used_focus:
            app.registry.note_invoked('productivity.focus')
        return '计时已更新'

    def _todo_command(self, command, p):
        app = self.app
        plugin = self.plugin('productivity')
        rows = plugin.ctx.get('todos', [])
        if command == 'todo.save':
            title = self.text(p.get('title'), '待办', 300)
            if p.get('id'):
                self._row(rows, p['id'])['title'] = title
            else:
                rows.append({'id': uuid.uuid4().hex, 'title': title, 'done': False, 'completed': None})
        elif command == 'todo.toggle':
            row = self._row(rows, p.get('id'))
            done = self.boolean(p.get('done'))
            was_done = bool(row.get('done'))
            row.update(done=done, completed=(row.get('completed') or datetime.now().isoformat()) if done else None)
        elif command == 'todo.delete':
            self._row(rows, p.get('id'))
            rows = [row for row in rows if row['id'] != p['id']]
        else:
            raise ValueError('未知待办操作')
        plugin.ctx.set('todos', rows)
        if command == 'todo.toggle' and done and not was_done:
            plugin.ctx.emit('success')
        if command == 'todo.save' and not p.get('id'):
            app.registry.note_invoked('productivity.todo')
        return '待办已更新'

    def _reminder_command(self, command, p):
        app = self.app
        plugin = self.plugin('productivity')
        rows = plugin.ctx.get('reminders', [])
        if command == 'reminder.save':
            title = self.text(p.get('title'), '提醒', 300)
            interval = self.number(p.get('interval', 0), 0, 525600)
            repeat = p.get('repeat', 'interval' if interval else 'none')
            if repeat not in REPEAT_LABELS:
                raise ValueError('请选择有效重复规则')
            if repeat == 'interval' and interval < 1:
                raise ValueError('重复间隔至少为1分钟')
            if repeat != 'interval':
                interval = 0
            if p.get('due'):
                due = datetime.fromisoformat(self.text(p['due'], '时间', 80))
                if due.tzinfo is not None:
                    raise ValueError('请使用本机时间，不包含时区后缀')
                self.number((due - datetime.now()).total_seconds() / 60, .001, 525600)
            else:
                minutes = self.number(p.get('minutes'), .001, 525600)
                due = datetime.now() + timedelta(minutes=minutes)
            row = self._row(rows, p['id']) if p.get('id') else {'id': uuid.uuid4().hex}
            if repeat == 'weekdays':
                while due.weekday() >= 5:
                    due += timedelta(days=1)
            if row.pop('schedule_error', False):
                row['paused'] = False
            row.update(title=title, due=due.isoformat(), interval=interval, repeat=repeat, done=False)
            if not p.get('id'):
                rows.append(row)
        elif command == 'reminder.paused':
            row = self._row(rows, p.get('id'))
            paused = self.boolean(p.get('paused'))
            if row.get('schedule_error'):
                raise ValueError('请先编辑并保存有效的提醒时间')
            if row.get('done'):
                raise ValueError('已完成的提醒请编辑时间后重新保存')
            if not paused and datetime.fromisoformat(row['due']) <= datetime.now():
                if repeat_kind(row) == 'none':
                    raise ValueError('此提醒已过期，请编辑新的提醒时间')
                row['due'] = next_due(row, datetime.now()).isoformat()
            row['paused'] = paused
        elif command == 'reminder.delete':
            self._row(rows, p.get('id'))
            rows = [row for row in rows if row['id'] != p['id']]
        elif command == 'reminder.snooze':
            row = self._row(rows, p.get('id'))
            # A separate one-shot preserves the repeating reminder schedule.
            rows.append({'id': uuid.uuid4().hex, 'title': row['title'],
                         'due': (datetime.now() + timedelta(minutes=5)).isoformat(), 'interval': 0, 'done': False})
        else:
            raise ValueError('未知提醒操作')
        plugin.ctx.set('reminders', rows)
        if command == 'reminder.save' and not p.get('id'):
            app.registry.note_invoked('productivity.reminder')
        return '提醒已更新'

    def _shortcut_command(self, command, p):
        plugin = self.plugin('shortcuts')
        rows = plugin.items()
        if command == 'shortcut.launch':
            return plugin.launch(self._row(rows, p.get('id')))
        if command == 'shortcut.save':
            name = self.text(p.get('name'), '名称', 120)
            target = p.get('target', '')
            kind = p.get('kind', '入口')
            if kind not in ('入口', '场景'):
                raise ValueError('未知入口类型')
            if kind == '场景':
                available = {row['id']: row for row in rows if row['kind'] == '入口'}
                ids = p.get('entry_ids')
                if ids is None:
                    target = self.text(target, '目标', 4096)
                    names = [n.strip() for n in re.split('[,，]', target) if n.strip()]
                    if not set(names).issubset(r['name'] for r in available.values()):
                        raise ValueError('场景只能包含已有快捷入口')
                    ids = scene_ids({'target': target}, rows)
                if not isinstance(ids, list) or not ids or any(not isinstance(k, str) or k not in available for k in ids):
                    raise ValueError('请选择已有快捷入口')
                ids = list(dict.fromkeys(ids))
                target = ', '.join(available[k]['name'] for k in ids)
            else:
                target = self.text(target, '目标', 4096)
            # Resolve old name references before an entry is renamed.
            for scene in rows:
                if scene['kind'] == '场景':
                    scene['entry_ids'] = scene_ids(scene, rows)
            if p.get('id'):
                row = self._row(rows, p['id'])
                row.update(name=name, target=target, kind=kind)
            else:
                row = {'id': uuid.uuid4().hex, 'name': name, 'target': target, 'kind': kind}
                rows.append(row)
            if kind == '场景':
                row['entry_ids'] = ids
        elif command == 'shortcut.delete':
            self._row(rows, p.get('id'))
            rows = [row for row in rows if row['id'] != p['id']]
        else:
            raise ValueError('未知快捷操作')
        plugin.save(rows)
        return '快捷入口已更新'

    def _usage_command(self, command, p):
        store = self.app.store
        plugin = self.plugin('usage')
        if command == 'usage.range':
            if type(p.get('days')) is not int or p['days'] not in (1, 7, 30):
                raise ValueError('统计范围仅支持 1、7、30 天')
            self.days = p['days']
        elif command == 'usage.scope':
            if p.get('scope') not in ('all', 'screen'):
                raise ValueError('请选择全部记录或屏幕上的应用')
            store.set('usage.view', p['scope'])
        elif command == 'usage.enabled':
            enabled = self.boolean(p.get('enabled'))
            if not enabled:
                store.flush_usage()
            plugin.ctx.set('enabled', enabled)
            plugin.last_app = None
            plugin.continuous = 0
        elif command in ('usage.category', 'usage.limit'):
            key = self.text(p.get('id'), '应用', 400)
            # Only a displayed, known canonical id may be modified.
            if key not in {row['id'] for row in self._usage()['records']}:
                raise ValueError('应用不在当前统计中，请刷新后再试')
            if command == 'usage.category':
                values = plugin.ctx.get('categories', {}) or {}
                category = self.text(p.get('category'), '分类', 40)
                category = apps.LABEL_TO_CATEGORY.get(category, category)
                if category not in apps.CATEGORIES:
                    raise ValueError('请选择已有分类')
                values[key] = category
                plugin.ctx.set('categories', values)
            else:
                plugin.set_limit(key, self.number(p.get('minutes'), 0, 1440))
        elif command == 'usage.break':
            plugin.ctx.set('break_minutes', self.number(p.get('minutes'), 0, 1440))
            plugin.continuous = 0
        else:
            raise ValueError('未知统计操作')
        return '统计设置已更新'

    def _settings(self, command, p):
        app, store = self.app, self.app.store
        if command == 'settings.focused':
            app.focused = self.boolean(p.get('enabled'))
        elif command == 'settings.dnd':
            enabled = self.boolean(p.get('enabled'))
            dnd_changed = enabled != bool(store.get('dnd', False))
            from desktop_pet.navigation import apply_dnd
            apply_dnd(app, enabled)
            if dnd_changed:
                app.registry.note_invoked('settings.dnd')
        elif command == 'settings.speech':
            store.set('companion.speech', self.boolean(p.get('enabled')))
        elif command == 'settings.frequency':
            from desktop_pet.services.motion import MotionSchedule
            rate = self.text(p.get('value'), '动作频率', 12)
            if rate not in MotionSchedule.periods:
                raise ValueError('未知动作频率')
            values = store.get('pet.behavior', {})
            store.set('pet.behavior', {**values, 'frequency': rate})
        elif command == 'settings.behavior':
            key = p.get('key')
            if key not in ('actions', 'responses'):
                raise ValueError('未知行为选项')
            values = store.get('pet.behavior', {})
            values[key] = self.boolean(p.get('enabled'))
            store.set('pet.behavior', values)
        elif command == 'settings.desktop':
            key = p.get('key')
            if key not in DESKTOP_OPTIONS:
                raise ValueError('未知桌面交互选项')
            enabled = self.boolean(p.get('enabled'))
            store.set('pet.' + key, enabled)
            # Fullscreen detection runs in the host, independent of a live renderer.
            if key != 'fullscreen' and app.renderer and app.renderer.ready:
                app.renderer.state(**{key: enabled})
        elif command == 'settings.drag_mode':
            mode = p.get('mode')
            if mode not in ('free', 'shift', 'locked'):
                raise ValueError('未知拖动方式')
            store.set('pet.drag_mode', mode)
            if app.renderer and app.renderer.ready:
                app.renderer.state(dragMode=mode)
        elif command == 'settings.visible':
            app.set_pet_hidden(not self.boolean(p.get('visible')))
        elif command == 'settings.recall':
            app.recall_pet()
            return '已将小汐移到当前屏幕右下角。'
        elif command == 'settings.scale':
            if not app.renderer_mode:
                raise ValueError('此大小设置仅适用于 WebP 角色')
            value = self.number(p.get('scale'), .5, 1.25)
            old_w, old_h = app.pet_width, app.pet_height
            new_w, new_h = app.renderer_size(value)
            # Keep the feet anchored in Qt logical coordinates, even on a left-hand screen.
            new_x = app.pet_x + old_w // 2 - new_w // 2
            new_y = (app.pet_y + old_h - pet_margins(old_w, old_h)[3]
                     - new_h + pet_margins(new_w, new_h)[3])
            store.write_batch({'live2d.scale': value, 'pet_position': [new_x, new_y]})
            app.renderer_scale = value
            app.pet_width, app.pet_height = new_w, new_h
            app.pet_x, app.pet_y = new_x, new_y
            if app.renderer:
                app.renderer.resize((new_w, new_h), (new_x, new_y))
        elif command == 'settings.favorites':
            ids = p.get('ids')
            if not isinstance(ids, list) or len(ids) > 4 or any(not isinstance(key, str) or key not in app.registry.items for key in ids) or len(set(ids)) != len(ids):
                raise ValueError('请选择最多四项不同的已有操作')
            store.set('navigation.favorites', ids)
        elif command == 'settings.double_click':
            key = p.get('id')
            if key not in {a.id for a in app.registry.category('companion')}:
                raise ValueError('双击操作须为已有互动动作')
            store.set('navigation.double_click', key)
        elif command == 'settings.favorite_hotkeys':
            store.set('navigation.favorite_hotkeys', self.boolean(p.get('enabled')))
            return '已保存，快捷键设置重启后生效'
        elif command == 'settings.startup':
            if not app.set_startup_enabled(self.boolean(p.get('enabled'))):
                raise ValueError('开机启动设置失败')
        else:
            raise ValueError('未知设置操作')
        return '设置已更新'
