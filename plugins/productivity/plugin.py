from datetime import datetime, timedelta
import logging
import re
import uuid
from tkinter import simpledialog, messagebox
from desktop_pet.services import TimerService
from desktop_pet.reminders import clock_due, next_due, reminder_time


def number(text):
    if text.isdigit():
        return int(text)
    digits = {'零':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
    if text == '半':
        return 0.5
    if text in digits:
        return digits[text]
    if '十' in text:
        a,b = text.split('十', 1)
        return digits.get(a,1)*10 + digits.get(b,0)
    raise ValueError('时长请使用数字，例如 30 分钟')


class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.timer = TimerService(ctx.app.store, self._set_focused)
        self.ctx.add_action(self.focus_label, self.focus_action, action_id='productivity.focus')
        self.ctx.add_action('结束计时', self.stop_focus, action_id='productivity.stop', enabled=lambda:bool(ctx.get('timer')))
        self.ctx.add_action('添加提醒', self.reminder_dialog, action_id='productivity.reminder')
        self.ctx.add_action('添加待办', self.todo_dialog, action_id='productivity.todo')
        # Old timer survives a restart; expired timers report once when next tick runs.

    def add_reminder(self, title, minutes, interval=0):
        if minutes <= 0 or minutes > 525600:
            raise ValueError('时长须在 0 到 525600 分钟之间')
        self._save_reminder(title, datetime.now() + timedelta(minutes=minutes), interval)

    def _save_reminder(self, title, due, interval=0):
        title = title.strip()
        if not title or len(title) > 300:
            raise ValueError('提醒内容须为 1–300 个字符')
        rows = self.ctx.get('reminders', [])
        rows.append({'id': uuid.uuid4().hex, 'title': title, 'due': due.isoformat(),
                     'interval': interval, 'done': False})
        self.ctx.set('reminders', rows)

    def add_at(self, title, hour, minute, day=None):
        due = clock_due(datetime.now(), hour, minute, day)
        self._save_reminder(title, due)
        return due.strftime('%m月%d日 %H:%M')

    def add_todo(self, title):
        rows = self.ctx.get('todos', [])
        rows.append({'id':uuid.uuid4().hex, 'title':title, 'done':False, 'completed':None})
        self.ctx.set('todos', rows)

    def _set_focused(self, value):
        # v1 plugin hosts keep the public attribute; App routes it to AppState.
        self.ctx.app.focused = bool(value)
        if not hasattr(self.ctx.app, 'state') and self.ctx.app.store.get('focused', False) != bool(value):
            self.ctx.app.store.set('focused', bool(value))

    def start_focus(self, minutes, expected_revision=None):
        self.timer.start(minutes, expected_revision=expected_revision)
        self.ctx.notify('专注开始', f'接下来的 {minutes:g} 分钟，一起专心做好一件事。')

    def focus_label(self):
        timer = self.ctx.get('timer')
        if not timer:
            return '开始 25 分钟专注'
        return ('继续' if timer.get('paused') else '暂停') + timer['kind']

    def focus_action(self):
        if not self.ctx.get('timer'):
            return self.start_focus(25)
        return self.toggle_pause()

    def toggle_pause(self):
        self.timer.toggle_pause()

    def start_dialog(self):
        minutes = simpledialog.askinteger('专注计时', '专注多少分钟？', initialvalue=25, minvalue=1, maxvalue=240, parent=self.ctx.parent)
        if minutes:
            try:
                self.start_focus(minutes)
                registry = getattr(self.ctx.app, 'registry', None)
                if registry is not None:
                    registry.note_invoked('productivity.focus')
            except ValueError as exc:
                messagebox.showinfo('专注计时', str(exc), parent=self.ctx.parent)

    def stop_focus(self):
        self.timer.stop()

    def start_break(self, expected_revision=None):
        self.timer.start(5, kind='休息', expected_revision=expected_revision)

    def tick(self, now):
        completed = self.timer.complete_due(now)
        if completed:
            timer, revision = completed
            if timer['kind'] == '专注':
                self.ctx.notify('专注计时结束', '做得不错，休息五分钟吧。计时完成不代表期间一直在电脑前。',
                                [('休息 5 分钟', lambda r=revision: self.start_break(r))])
            else:
                self.ctx.notify('休息结束', '准备好开始下一轮了吗？',
                                [('再专注 25 分钟', lambda r=revision: self.start_focus(25, r))])
        rows = self.ctx.get('reminders', [])
        ready = []
        invalid = 0
        for item in rows:
            if item.get('done') or item.get('paused'):
                continue
            try:
                due = reminder_time(item)
                if due > now:
                    continue
                following = next_due(item, now)
            except (KeyError, ValueError, TypeError, OverflowError):
                # One damaged schedule must not disable all reminders and timers.
                item.update(paused=True, schedule_error=True)
                invalid += 1
                continue
            if following:
                item['due'] = following.isoformat()
            else:
                item['done'] = True
            ready.append((due, item['title']))
        if not invalid and not ready:
            return
        messages = []
        for _, title in sorted(ready, key=lambda row: row[0]):
            actions = [('稍后 5 分钟', lambda t=title: self.add_reminder(t, 5)),
                       ('知道了', lambda: None)]
            messages.append(('到时间了', title, actions))
        if invalid:
            logging.warning('Paused %d invalid reminder schedule(s)', invalid)
            messages.append(('提醒时间异常', f'{invalid} 条提醒已暂停，请在小屋的已暂停列表中编辑时间。', None))
        self.ctx.app.notify_batch(messages, {'plugin.productivity.reminders': rows})

    def todo_dialog(self):
        return self.ctx.app.open_productivity_editor('todo')

    def reminder_dialog(self):
        return self.ctx.app.open_productivity_editor('reminder')

    def command(self, text):
        if text in ('暂停专注', '继续专注', '暂停计时', '继续计时'):
            timer = self.ctx.get('timer')
            if not timer:
                return '未完成：当前没有计时。'
            if timer.get('paused',False) != text.startswith('暂停'):
                self.toggle_pause()
            return '计时已暂停。' if text.startswith('暂停') else '计时已继续。'
        if text in ('结束计时', '结束专注'):
            self.stop_focus()
            return '已结束计时。'
        match = re.fullmatch(r'添加待办\s*[:：]?\s*(.+)', text)
        if match:
            self.add_todo(match[1])
            return '已添加待办：' + match[1]
        match = re.fullmatch(r'(每|)([\d一二两三四五六七八九十半]+)?\s*(分钟|小时)(?:后)?提醒我\s*(.+)', text)
        if match:
            n = number(match[2] or '1') * (60 if match[3] == '小时' else 1)
            self.add_reminder(match[4], n, n if match[1] else 0)
            return f'已设置：{("每" if match[1] else "在")}{n:g} 分钟{("" if match[1] else "后")}提醒你{match[4]}。'
        match = re.fullmatch(
            r'(今天|明天)?\s*(\d{1,2})\s*(?:[:：](\d{2})|点(?:(半|\d{1,2})分?)?)\s*提醒我\s*(.+)', text)
        if match:
            day, hour, colon_minutes, spoken_minutes, title = match.groups()
            minutes = 30 if spoken_minutes == '半' else int(colon_minutes or spoken_minutes or 0)
            due = self.add_at(title, int(hour), minutes, day)
            return f'已设置 {due} 提醒：{title}'
        match = re.fullmatch(r'(?:开始)?\s*(\d+)\s*分钟专注', text)
        if match:
            self.start_focus(int(match[1]))
            return f'已开始 {match[1]} 分钟专注。'
        if text in ('开启专注模式', '关闭专注模式'):
            self._set_focused(text.startswith('开启'))
            return '已' + text[:2] + '专注模式。'
