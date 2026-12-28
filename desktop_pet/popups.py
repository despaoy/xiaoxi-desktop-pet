"""Native, non-activating desktop notifications and diagnostic dialogs."""
import logging
import re
from datetime import datetime

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from . import platform_win
from .menu import menu_font, menu_palette, popup_anchor, reveal
from .navigation import apply_dnd
from .ui import safe
from .windowing import bubble_position


NOTIFICATION_EVENTS = {
    '休息一下吧': 'break', '应用使用提醒': 'limit', '到时间了': 'reminder',
    '专注开始': 'focus_start', '专注计时结束': 'focus_end', '休息结束': 'break_end',
}


def _label(text='', style=''):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setStyleSheet(style)
    return label


class _Card(QDialog):
    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QColor(self.colors.line))
            painter.setBrush(QColor(self.colors.card))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)


def _dialog(parent, title, *, floating=False):
    win = _Card(parent) if floating else QDialog(parent)
    win.setAttribute(Qt.WA_DeleteOnClose)
    win.setWindowTitle(title)
    p = win.colors = menu_palette()
    if floating:
        win.setFont(menu_font())
        win.setAttribute(Qt.WA_TranslucentBackground)
    win.setStyleSheet(f"""
        QDialog {{background: {'transparent' if floating else p.card}}}
        QLabel {{color: {p.ink}}}
        QPlainTextEdit {{background: {p.soft}; color: {p.ink}; border: 1px solid {p.line};
                         border-radius: 8px; padding: 6px}}
        QPushButton {{background: {p.soft}; color: {p.accent}; border-radius: 8px; padding: 6px 12px}}
        QPushButton:hover {{background: {p.hover}}}
    """)
    layout = QVBoxLayout(win)
    layout.setContentsMargins(14, 10, 14, 12)
    layout.setSpacing(7)
    return win


class _Usage(QDialog):
    """A compact, click-through-to-dashboard usage indicator."""

    def __init__(self, parent, minutes, pet, area, hover):
        super().__init__(parent)
        self.hover = hover
        self.colors = menu_palette()
        self.text = '统计读取失败' if minutes is None else f'已用 {minutes} 分钟'
        self.setAccessibleName(self.text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(menu_font(13, True))
        metrics = self.fontMetrics()
        pad = max(8, metrics.height() // 2)
        self.setFixedSize(metrics.horizontalAdvance(self.text) + 4 * pad, metrics.height() + 3 * pad)
        x, y, below = bubble_position(pet, area, self.width(), self.height())
        self.move(x, y)
        self.card = QRectF(1, pad if below else 1, self.width() - 2, self.height() - pad - 1)
        self.path = QPainterPath()
        self.path.addRoundedRect(self.card, 14, 14)
        cx = max(22, min(self.width() - 22, (pet[0] + pet[2]) / 2 - x))
        base = self.card.top() + 1 if below else self.card.bottom() - 1
        tip = QPainterPath()
        tip.moveTo(cx - 8, base)
        tip.lineTo(cx, 1 if below else self.height() - 1)
        tip.lineTo(cx + 8, base)
        tip.closeSubpath()
        self.path = self.path.united(tip)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor(self.colors.card))
            painter.setPen(QColor(self.colors.line))
            painter.drawPath(self.path)
            painter.setPen(QColor(self.colors.accent))
            painter.drawText(self.card, Qt.AlignCenter, self.text)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.path.contains(event.position()):
            self.accept()

    def leaveEvent(self, event):
        if self.hover:
            self.reject()


def _float(win, smooth):
    win.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                       Qt.WindowDoesNotAcceptFocus)
    win.setAttribute(Qt.WA_TranslucentBackground)
    win.setAttribute(Qt.WA_ShowWithoutActivating)
    win.setAttribute(Qt.WA_DeleteOnClose)
    reveal(win, smooth)
    win.finished.connect(win.fade.stop)


class PopupMixin:
    def show_renderer_failure(self, stage, message, detail):
        win = self.renderer_failure
        if win is None:
            win = self.renderer_failure = _dialog(self.root, 'WebP 形象加载失败')
            win.setWindowFlag(Qt.WindowStaysOnTopHint)
            win.resize(640, 430)
            layout = win.layout()
            layout.addWidget(_label(win.windowTitle(), 'font-size: 20px; font-weight: bold'))
            layout.addWidget(_label('请检查动画文件和下方错误信息，修复后点击“重试加载”。'))
            win.stage = _label(style='font-weight: bold')
            win.message = _label(style=f'color: {menu_palette().danger}')
            win.detail = QPlainTextEdit(readOnly=True)
            layout.addWidget(win.stage)
            layout.addWidget(win.message)
            layout.addWidget(win.detail)
            path = str(self.store.directory / 'app.log')
            layout.addWidget(_label('完整日志：' + path))
            row = QHBoxLayout()
            layout.addLayout(row)
            for label, callback in (
                ('重试加载', self.retry_renderer),
                ('打开日志', lambda: safe(self.root, lambda: platform_win.open_target(path))),
                ('退出程序', win.reject),
            ):
                button = QPushButton(label)
                button.clicked.connect(callback)
                row.addWidget(button)
            win.rejected.connect(self._quit_after_failure)
        win.stage.setText('失败阶段：' + stage)
        win.message.setText(message)
        win.detail.setPlainText(detail or '')
        win.showNormal()
        win.raise_()

    def _quit_after_failure(self):
        if self.renderer_failure is not None:
            self.renderer_failure = None
            self.close()

    def retry_renderer(self):
        self.scheduler.call_later(0, self.start_renderer)

    def close_renderer_failure(self):
        win, self.renderer_failure = self.renderer_failure, None
        if win:
            win.close()

    def hover(self, event=None):
        self.leave()
        if not self.pet_hidden and getattr(self, 'context_popup', None) is None:
            self.hover_job = self.scheduler.call_later(650, self.show_tooltip)

    def _cancel_hover(self):
        if self.hover_job is not None:
            self.scheduler.cancel(self.hover_job)
            self.hover_job = None

    def pointer_left_pet(self):
        self._cancel_hover()
        if self.tooltip:
            self.hover_job = self.scheduler.call_later(240, self._check_hover)

    def _check_hover(self):
        self.hover_job = None
        if self.tooltip and not self.tooltip.underMouse():
            self.leave()

    def leave(self, event=None):
        self._cancel_hover()
        if self.tooltip:
            self.tooltip.close()

    def show_tooltip(self):
        self.hover_job = None
        if self.pet_hidden or self.pet_occluded or self.bubble or self.tooltip or getattr(self, 'context_popup', None):
            return
        try:
            minutes = int(self.store.usage_total(datetime.now().date().isoformat()) // 60)
        except Exception:
            logging.exception('Usage tooltip unavailable')
            minutes = None
        self.tooltip = _Usage(self.root, minutes, *popup_anchor(self), hover=True)
        self.tooltip.finished.connect(self._tooltip_finished)
        _float(self.tooltip, self.store.get('pet.smooth', True))

    def _tooltip_finished(self, accepted):
        self.tooltip = None
        self._cancel_hover()
        if accepted:
            self.show_usage_dashboard()

    def toggle_dnd(self):
        value = not self.state.dnd
        apply_dnd(self, value)
        QMessageBox.information(self.root, '免打扰',
                                '已开启：提醒仅进入通知记录。' if value else '已关闭：到期提醒将显示气泡。')

    def show_history(self):
        text = '\n\n'.join(f"{x['at']} · {x['title']}\n{x['body']}" for x in self.history[-20:])
        win = _dialog(self.root, '最近通知')
        win.layout().addWidget(QPlainTextEdit(text or '暂无通知', readOnly=True))
        win.resize(540, 460)
        win.show()

    def notify(self, title, body, actions=None, character_event=True):
        if title in ('Codex', '训练监视') and (self.pet_hidden or self.pet_occluded):
            self.notifications.publish_batch([(title, body, actions)], history_only=True)
            return
        self.notify_batch([(title, body, actions)], character_event=character_event)

    def notify_batch(self, messages, settings=None, character_event=True):
        decorated = []
        speak = (character_event and 'companion' in self.plugins.plugins
                 and self.store.get('companion.speech', True))
        for title, message, actions in messages:
            body = message
            event = NOTIFICATION_EVENTS.get(title)
            if speak and event:
                line = self.dialogue.choose(event, force=True)
                if line:
                    body = line + '\n' + body
            decorated.append((title, body, actions))
        if self.notifications.publish_batch(decorated, settings):
            self.next_bubble()

    def dismiss_bubble(self):
        win, self.bubble = self.bubble, None
        if win:
            win.close()

    def next_bubble(self):
        if self.bubble or not self.queue or self.pet_occluded:
            return
        notification = self.notifications.next()
        if notification is None:
            return
        self.leave()
        title, body, actions = notification
        if event := NOTIFICATION_EVENTS.get(title):
            self.character_response(event)
        pet, area = popup_anchor(self)
        match = (title == '应用使用提醒' and not actions
                 and re.search(r'今日已使用 (\d+) 分钟。$', body))
        if match:
            win = _Usage(self.root, int(match.group(1)), pet, area, hover=False)
        else:
            win = _notification(self.root, title, body, actions, pet, area)
        self.bubble = win

        def finish(index):
            if self.bubble is not win:
                return
            self.bubble = None
            if index and actions:
                safe(self.root, actions[index - 1][1])
            self.scheduler.call_later(200, self.next_bubble)

        win.finished.connect(finish)
        timer = QTimer(win, singleShot=True)
        timer.timeout.connect(win.reject)
        timer.start(6500 if match or title == '小汐' else 20000)
        _float(win, self.store.get('pet.smooth', True))


def _notification(parent, title, body, actions, pet, area):
    win = _dialog(parent, title, floating=True)
    layout = win.layout()
    header = QHBoxLayout()
    layout.addLayout(header)
    heading = _label(title, f'color:{win.colors.accent}')
    heading.setFont(menu_font(14, True))
    header.addWidget(heading, 1)
    width_limit = min(300, area[2] - area[0])
    measure = win.fontMetrics().horizontalAdvance
    measured = max((measure(line) for line in body.splitlines()), default=0) if len(body) <= 180 else width_limit
    if (len(body) > 180 or body.count('\n') >= 6 or
            any(measure(token) > width_limit - 32 for token in re.findall(r'[!-~]+', body))):
        content = QPlainTextEdit(body, readOnly=True)
        content.setMinimumHeight(65)
    else:
        content = _label(body)
    layout.addWidget(content)
    if actions:
        row = QHBoxLayout()
        layout.addLayout(row)
        for index, (caption, _) in enumerate(actions, start=1):
            button = QPushButton(caption)
            button.clicked.connect(lambda checked=False, code=index: win.done(code))
            row.addWidget(button)
        row.addStretch()
    close = QPushButton('×')
    close.setFixedSize(24, 24)
    close.setAccessibleName('关闭')
    close.setCursor(Qt.PointingHandCursor)
    close.setStyleSheet(f"""
        QPushButton {{background:transparent;color:{win.colors.muted};font-size:17px;padding:0}}
        QPushButton:hover {{background:{win.colors.hover};color:{win.colors.ink}}}
    """)
    close.clicked.connect(win.reject)
    header.addWidget(close)
    width = min(area[2] - area[0], max(196, layout.minimumSize().width(), min(width_limit, measured + 34)))
    height = layout.totalHeightForWidth(width) if isinstance(content, QLabel) else 202
    height = min(area[3] - area[1], max(layout.minimumSize().height(), height))
    win.resize(width, height)
    win.move(*bubble_position(pet, area, width, height)[:2])
    return win
