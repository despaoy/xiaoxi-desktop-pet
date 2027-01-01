"""Compact native menu and flyouts in Qt logical coordinates."""
from datetime import datetime
import logging
import math
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from desktop_pet.action_usage import recommended_actions
from desktop_pet.actions import CATEGORIES
from desktop_pet.menu_style import arc_metrics, shortcut_presentation, wrap_label
from desktop_pet.theme import DARK, LIGHT

BASE = Path(__file__).resolve().parent.parent

SUB_WIDTH = 178

CATEGORY_ICONS = {
    'companion': 'heart', 'productivity': 'bell', 'shortcuts': 'folder',
    'usage': 'chart', 'settings': 'settings',
}


def menu_palette():
    return DARK if QSettings('XiaoXi', 'Hub').value('dark', False, type=bool) else LIGHT


def menu_font(size=13, bold=False):
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def reveal(win, smooth):
    # Window opacity keeps hit regions and text at their final native resolution.
    win.fade = QPropertyAnimation(win, b'windowOpacity', win)
    if smooth:
        win.fade.setDuration(115)
        win.fade.setEasingCurve(QEasingCurve.OutCubic)
        win.fade.setStartValue(.68)
        win.fade.setEndValue(1.)
        win.fade.start()
    win.show()


def clamp_position(x, y, width, height, screen_w, screen_h):
    return (max(0, min(int(x), max(0, screen_w - width - 8))),
            max(0, min(int(y), max(0, screen_h - height - 8))))


def avoid_rectangles(x, y, width, height, screen_w, screen_h, obstacles):
    """Keep a popup on screen, preferring the nearest unobstructed position."""
    candidates = [(x, y)]
    for left, top, right, bottom in obstacles:
        candidates.extend(((right + 12, y), (left - width - 12, y),
                           (x, top - height - 12), (x, bottom + 12)))
    def score(point):
        px, py = point
        overlap = sum(max(0, min(px + width, r) - max(px, l)) *
                      max(0, min(py + height, b) - max(py, t))
                      for l, t, r, b in obstacles)
        return overlap, (px - x)**2 + (py - y)**2
    return min((clamp_position(a, b, width, height, screen_w, screen_h)
                for a, b in candidates), key=score)


def bounds(rect):
    return rect.x(), rect.y(), rect.x() + rect.width(), rect.y() + rect.height()


def popup_anchor(app):
    widget = getattr(getattr(app, 'renderer', None), 'widget', None)
    if widget is not None:
        return bounds(widget.frameGeometry()), bounds(widget.screen().availableGeometry())
    x, y = getattr(app, 'pet_x', 0), getattr(app, 'pet_y', 0)
    rect = (x, y, x + getattr(app, 'pet_width', 0), y + getattr(app, 'pet_height', 0))
    screen = QApplication.screenAt(QPoint(x, y)) or app.root.screen()
    return rect, bounds(screen.availableGeometry())


def draw_menu_icon(painter, x, y, name, size=18, color=LIGHT.accent):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(x, y)
    painter.scale(size / 20, size / 20)
    painter.setPen(QPen(QColor(color), max(28 / size, 20 / 11), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)

    def line(values, smooth=False):
        points = [QPointF(a, b) for a, b in zip(values[::2], values[1::2])]
        path = QPainterPath(points[0])
        for index, point in enumerate(points[1:], 1):
            if smooth and index < len(points) - 1:
                path.quadTo(point, (point + points[index+1]) * .5)
            else:
                path.lineTo(point)
        painter.drawPath(path)

    def oval(values):
        painter.drawEllipse(QRectF(QPointF(*values[:2]), QPointF(*values[2:])))

    if name == 'grid':
        for u in (2, 11.5):
            for v in (2, 11.5):
                painter.drawRoundedRect(QRectF(u, v, 6.5, 6.5), 1.4, 1.4)
    elif name == 'folder':
        line([2,5,2,17,18,17,18,7,10,7,8,4,2,4,2,5])
    elif name == 'speaker':
        line([2,8,6,8,11,4,11,17,6,13,2,13,2,8])
        line([14,7,16,10,14,14], smooth=True)
        line([17,4,20,10,17,17], smooth=True)
    elif name in ('eye','eye_off'):
        line([1,10,5,5,10,4,15,5,19,10,15,15,10,16,5,15,1,10], smooth=True)
        oval([7,7,13,13])
        if name == 'eye_off':
            line([2,2,18,18])
    elif name == 'power':
        painter.drawArc(QRectF(3, 3, 14, 15), 130 * 16, 280 * 16)
        line([10,1,10,10])
    elif name == 'moon':
        line([13,2,6,3,2,8,3,14,8,18,14,17,18,12,12,13,8,9,9,4,13,2], smooth=True)
    elif name == 'wave':
        line([4,10,3,7,4,6,8,10,5,4,6,3,10,8,9,2,11,2,13,8,14,4,16,5,16,13,
              14,17,10,19,6,17,2,12,3,11,6,13], smooth=True)
        line([16,1,18,2,19,5], smooth=True)
    elif name == 'nod':
        oval([2,2,18,18])
        line([5,9,7,10,8,9])
        line([12,9,13,10,15,9])
        line([7,12,10,15,13,12], smooth=True)
    elif name == 'think':
        line([5,13,1,11,1,6,4,3,10,2,16,3,19,6,19,10,16,13,11,14,8,14,4,18,5,13], smooth=True)
        for dot in (6,10,14):
            line([dot,7.7,dot,8.3])
    elif name == 'heart':
        line([10,17,3,10,2,6,5,3,8,3,10,6,12,3,15,3,18,6,17,10,10,17], smooth=True)
    elif name == 'clock':
        oval([3,3,17,17])
        line([10,6,10,10,14,12])
    elif name == 'chart':
        line([3,17,3,11,6,11,6,17,3,17])
        line([9,17,9,3,12,3,12,17,9,17])
        line([15,17,15,7,18,7,18,17,15,17])
    elif name == 'settings':
        oval([5,5,15,15])
        oval([8,8,12,12])
        for values in ([10,1,10,4],[10,16,10,19],[1,10,4,10],[16,10,19,10],
                       [3,3,5,5],[15,15,17,17],[3,17,5,15],[15,5,17,3]):
            line(values)
    elif name == 'bell':
        line([4,14,5,11,5,7,7,3,13,3,15,7,15,11,16,14],smooth=True)
        line([3,15,17,15])
        line([8,18,12,18])
    elif name == 'check':
        line([3,10,8,15,17,5])
    elif name == 'home':
        line([2,9,10,2,18,9])
        line([4,8,4,18,8,18,8,12,12,12,12,18,16,18,16,8])
    else:
        line([10,1,12,8,19,10,12,12,10,19,8,12,1,10,8,8,10,1])
    painter.restore()


def clock_text(seconds):
    seconds = max(0, math.ceil(seconds))
    if seconds >= 3600:
        return f'{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}'
    return f'{seconds // 60}:{seconds % 60:02d}'


def label(text, color, size=13, bold=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setFont(menu_font(size, bold))
    widget.setStyleSheet(f'color:{color}')
    return widget


def _round_pixmap(pix, logical=32, ratio=1.0):
    px = round(logical * ratio)
    result = QPixmap(px, px)
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.transparent)
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(QRectF(1, 1, logical - 2, logical - 2))
        painter.setClipPath(clip)
        scaled = pix.scaled(px, px, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio)
        painter.drawPixmap((logical - scaled.width() / ratio) / 2,
                           (logical - scaled.height() / ratio) / 2, scaled)
        painter.setClipping(False)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
        painter.drawEllipse(QRectF(1, 1, logical - 2, logical - 2))
    return result


class Button(QAbstractButton):
    def __init__(self, menu, title, icon, callback, *, tile=False, category=None, danger=False,
                 enabled=True, flyout=False, orb=False, mini_orb=False, tip=None):
        super().__init__()
        self.menu, self.category = menu, category
        self.tile, self.danger, self.flyout = tile, danger, flyout
        self.orb, self.mini_orb = orb, mini_orb
        self.symbol = icon
        self.setText(title)
        self.setFont(menu_font(12 if (tile or orb or mini_orb) else 13))
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        if self.mini_orb:
            self.setFixedSize(46, 56)
        elif self.orb:
            self.setFixedHeight(74 + self.fontMetrics().height() * len(title.splitlines()))
        elif category:
            self.setFixedHeight(34)
        else:
            self.setFixedHeight(max(28, self.fontMetrics().height() * len(title.splitlines()) + 8))
        self.setEnabled(enabled)
        self.setFocusPolicy(Qt.StrongFocus)
        if enabled:
            self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(callback)

    def enterEvent(self, event):
        if self.category:
            self.menu.schedule_submenu(self)
        elif not self.flyout:
            self.menu.close_submenu()
        self.update()

    def leaveEvent(self, event):
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Left, Qt.Key_Right):
            if self.category and event.key() == Qt.Key_Right:
                self.click()
            else:
                self.window().keyPressEvent(event)
        elif event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        colors = self.menu.colors
        dark = colors is DARK
        active = (self.hasFocus() or self.underMouse() or self is self.menu.active_anchor) and self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        ink = colors.accent if active else colors.ink
        accent = colors.accent
        if self.danger:
            ink = accent = colors.danger if active else colors.muted
        if self.isDown():
            painter.translate(0, 1)
        if not self.isEnabled():
            ink = accent = colors.disabled
        if self.category and not active:
            accent = '#dbd0fa' if dark else '#796395'
        if self.orb or self.mini_orb:
            self.draw_orb(painter, active, dark, accent)
            return
        if active or (self.tile and not self.category):
            fill = (colors.warning if self.danger else colors.hover) if active else colors.soft
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(self.rect(), 11, 11)
        if self.category and self.width() < self.fontMetrics().horizontalAdvance(self.text()) + 20:
            draw_menu_icon(painter, (self.width()-18)/2, (self.height()-18)/2, self.symbol, 18, accent)
            return
        size = 16 if self.tile else 18
        left = 8
        if self.tile:
            width = max(self.fontMetrics().horizontalAdvance(s) for s in self.text().splitlines())
            left = max(1, (self.width() - width - (20 if self.symbol else 0)) // 2)
        if self.symbol:
            draw_menu_icon(painter, left, (self.height() - size) / 2, self.symbol, size, accent)
            left += 20 if self.tile else 28
        painter.setPen(QColor(ink))
        painter.drawText(self.rect().adjusted(left, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())

    def draw_orb(self, p, active, dark, accent):
        small = self.mini_orb
        cx = self.width()/2
        cy = 18 if small else 33
        radius = min(14 if small else 26, cx-4) + int(active)
        center = QPointF(cx, cy)
        p.setPen(Qt.NoPen)
        for i in range(6, 0, -1):
            p.setBrush(QColor(19, 10, 50, 14 if dark else 8))
            p.drawEllipse(center + QPointF(0, 3), radius+i, radius+i)
        if active:
            glow = QRadialGradient(center, radius+9)
            glow.setColorAt(0, QColor('#eac3fc'))
            glow.setColorAt(.78, QColor(225, 149, 236, 170))
            glow.setColorAt(1, Qt.transparent)
            p.setBrush(glow)
            p.drawEllipse(center, radius+9, radius+9)
        fill = QLinearGradient(cx-radius, cy-radius, cx+radius, cy+radius)
        tones = ('#514b75','#313354','#514171') if dark else ('#fff6f9','#f6f3fc','#e2dbf6')
        for t, tone in zip((0, .5, 1), tones):
            fill.setColorAt(t, QColor(tone))
        rim = QColor(255,255,255,105 if dark else 238)
        p.setPen(QPen(rim, 1.3))
        p.setBrush(fill)
        p.drawEllipse(center, radius, radius)
        sheen = QRadialGradient(center - QPointF(radius*.42, radius*.53), radius*1.15)
        sheen.setColorAt(0, QColor(255, 250, 246, 55 if dark else 218))
        sheen.setColorAt(1, QColor(255, 215, 249, 0))
        p.setBrush(sheen)
        p.setPen(Qt.NoPen)
        p.drawEllipse(center, radius-1, radius-1)
        if active:
            p.setPen(QPen(rim, 1))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, radius+3, radius+3)
        size = 16 if small else 22
        color = accent if active or self.danger else ('#ded5ff' if dark else '#796395')
        draw_menu_icon(p, cx-size/2, cy-size/2, self.symbol, size, color)
        # One text pass on a local contrast surface, independent of the wallpaper.
        fm = self.fontMetrics()
        lines = self.text().splitlines() or ['']
        width = min(self.width()-2, max(map(fm.horizontalAdvance, lines))+12)
        rect = QRectF((self.width()-width)/2, 34 if small else 63,
                      width, fm.lineSpacing()*len(lines)+4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(30, 29, 53, 226) if dark else QColor(252, 249, 255, 232))
        p.drawRoundedRect(rect, 8, 8)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setPen(QColor(self.menu.colors.danger if self.danger and active else self.menu.colors.ink))
        p.drawText(rect, Qt.AlignCenter, self.text())


class MenuTimer(QWidget):
    def __init__(self, menu, service):
        super().__init__()
        self.menu, self.service = menu, service
        self.revision = service.revision
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 12, 8)
        row.setSpacing(6)
        self.caption = label('', menu.colors.ink, 12, True)
        row.addWidget(self.caption, 1)
        self.controls = {}
        for delta in (-5, 5):
            button = Button(menu, f'{delta:+} 分', None, lambda checked=False, d=delta: self.adjust(d), tile=True)
            button.setFixedWidth(44)
            self.controls[delta] = button
            row.addWidget(button)
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.refresh)
        self.tick.start(1000)
        self.refresh()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        dark = self.menu.colors is DARK
        body = QRectF(self.rect()).adjusted(4, 2, -4, -4)
        r = body.height() / 2
        painter.setPen(Qt.NoPen)
        for i in (1, 2):
            painter.setBrush(QColor(0, 0, 0, 22 - 8 * i) if dark else QColor(80, 60, 160, 12 - 4 * i))
            painter.drawRoundedRect(body.translated(0, 1.5).adjusted(-i, -i, i, i), r + i, r + i)
        fill = QLinearGradient(body.topLeft(), body.bottomLeft())
        if dark:
            fill.setColorAt(0, QColor(44, 48, 78, 228))
            fill.setColorAt(1, QColor(30, 34, 58, 236))
        else:
            fill.setColorAt(0, QColor(255, 255, 255, 238))
            fill.setColorAt(1, QColor(246, 243, 255, 226))
        rim = QColor(215, 205, 255, 70) if dark else QColor(255, 255, 255, 230)
        painter.setBrush(fill)
        painter.setPen(QPen(rim, 1))
        painter.drawRoundedRect(body, r, r)

    def enterEvent(self, event):
        self.menu.close_submenu()

    def refresh(self):
        timer = self.service.current
        if not timer or self.service.revision != self.revision:
            self.error('计时已变化，请重新打开菜单')
            return
        seconds = timer['remaining'] if timer.get('paused') else (
            datetime.fromisoformat(timer['due']) - datetime.now()).total_seconds()
        state = '暂停' if timer.get('paused') else '剩余'
        self.caption.setText(f"{timer['kind']}{state} {clock_text(seconds)}")
        for delta, button in self.controls.items():
            allowed = seconds > 0 and seconds + delta * 60 > 0 and timer['minutes'] + delta <= 240
            button.setEnabled(allowed)

    def adjust(self, delta):
        try:
            self.service.adjust(delta, expected_revision=self.revision)
        except ValueError as exc:
            self.error(str(exc))
            return
        except Exception:
            logging.exception('Menu timer adjustment failed')
            self.error('计时保存失败，请检查日志')
            return
        self.revision = self.service.revision
        self.refresh()

    def error(self, text):
        self.tick.stop()
        for button in self.controls.values():
            button.hide()
        self.caption.setStyleSheet(f'color:{self.menu.colors.danger}')
        self.caption.setWordWrap(True)
        self.caption.setText(text)


class Card(QWidget):
    RADIUS = 16

    def __init__(self, app, width, *, inset=8, palette=None):
        super().__init__(app.root, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.NoDropShadowWindowHint)
        self.app = app
        self.colors = palette or menu_palette()
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedWidth(width)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(inset, inset + 1, inset, inset + 3)
        self.body.setSpacing(4)
        self.placement_area = bounds(app.root.screen().availableGeometry())
        self.placement_obstacles = []
        self.rows = []
        self.scroll = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        dark = self.colors is DARK
        body = QRectF(self.rect()).adjusted(4, 3, -4, -5)
        r = self.RADIUS
        painter.setPen(Qt.NoPen)
        for i in range(1, 4):
            alpha = 30 - 8 * i if dark else 14 - 4 * i
            color = QColor(0, 0, 0, alpha) if dark else QColor(60, 40, 120, alpha)
            painter.setBrush(color)
            painter.drawRoundedRect(body.translated(0, 1.5).adjusted(-i, -i, i, i), r + i, r + i)
        fill = QLinearGradient(body.topLeft(), body.bottomLeft())
        fill.setColorAt(0, QColor(self.colors.card))
        fill.setColorAt(1, QColor(self.colors.soft))
        edge = QColor(self.colors.line)
        edge.setAlpha(150)
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1))
        painter.drawRoundedRect(body, r, r)
        painter.setPen(QPen(QColor(255, 255, 255, 28 if dark else 200), 1))
        painter.drawLine(QPointF(body.left() + r, body.top() + 0.5),
                         QPointF(body.right() - r, body.top() + 0.5))

    def add_rows(self, rows):
        self.rows = rows
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(f"""
            QScrollArea, QScrollArea > QWidget > QWidget {{ border: none; background:transparent; }}
            QScrollBar:vertical {{ width: 7px; background:transparent; }}
            QScrollBar::handle:vertical {{ background:{self.colors.line}; min-height:18px; border-radius:3px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
        """)
        content = QWidget()
        stack = QVBoxLayout(content)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        for row in rows:
            stack.addWidget(row)
        self.scroll.setWidget(content)
        self.scroll.setFixedHeight(sum(row.height() for row in rows))
        self.body.addWidget(self.scroll)

    def finish(self, x, y, focus=True):
        left, top, right, bottom = self.placement_area
        self.body.activate()
        excess = self.sizeHint().height() - (bottom - top - 16)
        if self.scroll is not None and excess > 0:
            self.scroll.setFixedHeight(max(28, self.scroll.height() - excess))
            self.body.activate()
        self.setFixedHeight(self.sizeHint().height())
        obstacles = [(a-left, b-top, c-left, d-top) for a, b, c, d in self.placement_obstacles]
        dx, dy = avoid_rectangles(x-left, y-top, self.width(), self.height(),
                                  right-left, bottom-top, obstacles)
        self.move(dx + left, dy + top)
        self.setAttribute(Qt.WA_ShowWithoutActivating, not focus)
        reveal(self, self.app.store.get('pet.smooth', True))
        if focus:
            self.activateWindow()
            self.setFocus()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.menu.close()
        elif key in (Qt.Key_Down, Qt.Key_Up) or (self is self.menu and key in (Qt.Key_Left, Qt.Key_Right)):
            rows = [row for row in self.rows if row.isEnabled()]
            if rows:
                current = self.focusWidget()
                step = 1 if key in (Qt.Key_Down, Qt.Key_Right) else -1
                index = rows.index(current) if current in rows else (-1 if step > 0 else 0)
                target = rows[(index + step) % len(rows)]
                target.setFocus(Qt.TabFocusReason)
                if self.scroll is not None:
                    self.scroll.ensureWidgetVisible(target, 0, 0)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.fade.stop()
        super().closeEvent(event)


class Submenu(Card):
    def __init__(self, menu, category):
        actions = menu.app.registry.category(category)
        titles = ['回到待机' if a.id == 'companion.idle' else str(a.title) for a in actions]
        measure = QFontMetrics(menu_font()).horizontalAdvance
        width = max(SUB_WIDTH, min(380, max(map(measure, titles), default=0) + 66))
        width = min(width, menu.placement_area[2] - menu.placement_area[0] - 16)
        super().__init__(menu.app, width, palette=menu.colors)
        self.menu = menu
        self.placement_area = menu.placement_area
        self.placement_obstacles = menu.placement_obstacles
        header = label(CATEGORIES[category][0], self.colors.muted, 12, True)
        header.setContentsMargins(8, 4, 0, 2)
        self.body.addWidget(header)
        if category == 'productivity':
            self._reminder_line()
        rows = []
        for action, title in zip(actions, titles):
            lines = wrap_label(title, measure, max(1, width - 66))
            icon = shortcut_presentation(action.id, action.title)[1]
            rows.append(Button(menu, '\n'.join(lines), icon,
                               lambda checked=False, key=action.id: menu.run(self.app.invoke_action, key),
                               enabled=self.app.registry.available(action), flyout=True))
        if rows:
            self.add_rows(rows)
        else:
            self.body.addWidget(label('此分类没有可用操作', self.colors.muted))

    def enterEvent(self, event):
        self.menu.cancel_pending()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Left:
            self.menu.close_submenu()
            self.menu.activateWindow()
            self.menu.setFocus()
        else:
            super().keyPressEvent(event)

    def _reminder_line(self):
        reminders = self.app.store.get('plugin.productivity.reminders', [])
        try:
            upcoming = min((r for r in reminders if not r.get('done')), key=lambda r: r['due'])
            due = datetime.fromisoformat(upcoming['due']).strftime('%H:%M')
        except (AttributeError, KeyError, TypeError, ValueError):
            return
        caption = label('', self.colors.muted, 11)
        text = f"下次提醒 {due} · {upcoming.get('title', '')}"
        caption.setText(caption.fontMetrics().elidedText(text, Qt.ElideRight, self.width() - 30))
        caption.setToolTip(text)
        self.body.addWidget(caption)


class _CategoryPill(QWidget):
    def __init__(self, menu):
        super().__init__()
        self.menu = menu
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(12, 5, 12, 7)
        self.row.setSpacing(2)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        dark = self.menu.colors is DARK
        body = QRectF(self.rect()).adjusted(4, 2, -4, -4)
        r = min(24.0, body.height() / 2)
        painter.setPen(Qt.NoPen)
        for i in (1, 2, 3):
            alpha = 26 - 7 * i if dark else 14 - 4 * i
            color = QColor(0, 0, 0, alpha) if dark else QColor(70, 50, 150, alpha)
            painter.setBrush(color)
            painter.drawRoundedRect(body.translated(0, 2).adjusted(-i, -i, i, i), r + i, r + i)
        fill = QLinearGradient(body.topLeft(), body.bottomLeft())
        if dark:
            fill.setColorAt(0, QColor(42, 46, 74, 224))
            fill.setColorAt(1, QColor(28, 31, 52, 234))
        else:
            fill.setColorAt(0, QColor(255, 255, 255, 236))
            fill.setColorAt(1, QColor(246, 243, 255, 224))
        rim = QColor(215, 205, 255, 72) if dark else QColor(255, 255, 255, 230)
        painter.setBrush(fill)
        painter.setPen(QPen(rim, 1))
        painter.drawRoundedRect(body, r, r)
        painter.setPen(QPen(QColor(255, 255, 255, 36 if dark else 220), 1))
        painter.drawLine(QPointF(body.left() + r, body.top() + 0.5),
                         QPointF(body.right() - r, body.top() + 0.5))


class ContextMenu(Card):
    def __init__(self, app, x, y):
        actions = tuple(recommended_actions(app.registry, app.store,
                          preferred=('productivity.focus', 'companion.wave', 'companion.idle')))
        pet, area = popup_anchor(app)
        screen = QApplication.screenAt(QPoint(x, y))
        if screen:
            area = bounds(screen.availableGeometry())
        measure = QFontMetrics(menu_font(12)).horizontalAdvance
        orb_specs = []
        for action in actions:
            tip = action.title
            title, icon = shortcut_presentation(action.id, tip)
            orb_specs.append((title, icon, tip, lambda checked=False, key=action.id: self.run(app.invoke_action, key)))
        orb_specs.extend([
            ('小屋', 'home', '打开功能小屋', lambda: self.run(app.show_hub)),
            ('工作台', 'grid', '打开工作台', lambda: self.run(app.show_hub, 'workbench')),
        ])
        names = dict(companion='动作', productivity='提醒', shortcuts='快捷', usage='统计', settings='设置')
        width, budget = arc_metrics(area[2] - area[0], len(orb_specs))
        super().__init__(app, width, inset=4)
        self.body.setSpacing(6)
        self.menu = self
        self.placement_area = area
        if pet[2] > pet[0] and pet[3] > pet[1]:
            self.placement_obstacles = [pet]
        self.quick_actions = actions
        self.flyout = self.active_anchor = self.pending = self.timer_strip = None
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.timeout.connect(lambda: self.open_submenu(self.pending))

        # Curved row, with the outside two shortcuts near the category strip.
        arc = QHBoxLayout()
        arc.setSpacing(0)
        self.quick_buttons = []
        rise = min(86, max(0, (area[3]-area[1]-260)//2))
        for i, (title, icon, tip, cb) in enumerate(orb_specs):
            distance = abs(2 * i / (len(orb_specs) - 1) - 1)
            dy = round(rise * distance**1.8)
            text = '\n'.join(wrap_label(title, measure, budget))
            btn = Button(self, text, icon, cb, orb=True, tip=tip)
            if i < len(actions):
                self.quick_buttons.append(btn)
            slot = QVBoxLayout()
            slot.setContentsMargins(0, dy, 0, rise-dy)
            slot.addWidget(btn)
            arc.addLayout(slot, 1)
        self.body.addLayout(arc)

        # Show a separate timer only during an active session.
        plugins = getattr(getattr(self.app, 'plugins', None), 'plugins', {})
        service = getattr(plugins.get('productivity'), 'timer', None)
        if service and service.current:
            self.timer_strip = MenuTimer(self, service)
            timer_row = QHBoxLayout()
            timer_row.addStretch()
            timer_row.addWidget(self.timer_strip)
            timer_row.addStretch()
            self.body.addLayout(timer_row)

        pill = _CategoryPill(self)
        self.avatar = label('汐', self.colors.accent, 16, True)
        self.avatar.setFixedSize(32, 32)
        self.avatar.setAlignment(Qt.AlignCenter)
        portrait = QPixmap(str(BASE / 'assets/ui/menu-portrait-lavender.png'))
        if not portrait.isNull():
            ratio = max(1.0, self.devicePixelRatioF())
            self.avatar.setPixmap(_round_pixmap(portrait, 32, ratio))
        status = '免打扰' if self.app.store.get('dnd', False) else '专注中' if getattr(self.app, 'focused', False) else '小汐'
        self.avatar.setToolTip(status)
        pill.row.addWidget(self.avatar)
        self.avatar.setVisible(width >= 315)
        self.category_rows = {}
        for key, (title, _) in CATEGORIES.items():
            btn = Button(self, names.get(key, title), CATEGORY_ICONS[key],
                         lambda checked=False, k=key: self.open_submenu(self.category_rows[k], True),
                         tile=True, category=key, tip=title)
            self.category_rows[key] = btn
            pill.row.addWidget(btn, 1)
        self.rows = list(self.category_rows.values())
        self.body.addWidget(pill)
        bottom = QHBoxLayout()
        bottom.setSpacing(2)
        bottom.addStretch()
        visibility = '显示' if app.pet_hidden else '隐藏'
        bottom.addWidget(Button(self, visibility, 'eye' if app.pet_hidden else 'eye_off',
                                lambda: self.run(app.toggle_pet_visibility), mini_orb=True, tip=visibility + '宠物'))
        bottom.addWidget(Button(self, '退出', 'power', lambda: self.run(app.close),
                                danger=True, mini_orb=True, tip='退出桌宠'))
        bottom.addSpacing(6)
        self.body.addLayout(bottom)

        if self.placement_obstacles:
            l, t, r, b = pet
            x = l-width-6 if l-area[0] >= width+6 else r+6
            y = (t+b-self.sizeHint().height())//2
        else:
            x, y = x+6, y+6
        self.finish(x, y)
        QApplication.instance().installEventFilter(self)
        self._sync_menu(True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        dark = self.colors is DARK
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(220, 210, 255, 145) if dark else QColor(155, 135, 245, 135))
        for fx, fy, r in ((.09,.25,4),(.35,.035,6),(.70,.05,3),(.87,.22,7),(.25,.54,4)):
            painter.save()
            painter.translate(self.width() * fx, self.height() * fy)
            star = QPainterPath()
            star.moveTo(0, -r)
            star.quadTo(0, 0, r, 0)
            star.quadTo(0, 0, 0, r)
            star.quadTo(0, 0, -r, 0)
            star.quadTo(0, 0, 0, -r)
            painter.drawPath(star)
            painter.restore()

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            self.close()
            event.accept()
            return
        super().mousePressEvent(event)

    def run(self, callback, *args):
        self.close()
        callback(*args)

    def keyPressEvent(self, event):
        key = event.key()
        if Qt.Key_1 <= key < Qt.Key_1 + len(self.quick_buttons):
            self.quick_buttons[key - Qt.Key_1].click()
        elif key == Qt.Key_H:
            self.run(self.app.show_hub)
        elif key == Qt.Key_W:
            self.run(self.app.show_hub, 'workbench')
        else:
            super().keyPressEvent(event)

    def schedule_submenu(self, anchor):
        if anchor is not self.active_anchor:
            # Keep the old flyout usable during a diagonal pointer crossing.
            self.pending = anchor
            self.hover.start(180 if self.flyout else 130)
        else:
            self.cancel_pending()

    def cancel_pending(self):
        self.hover.stop()
        self.pending = None

    def open_submenu(self, anchor, focus=False):
        self.cancel_pending()
        if anchor is None:
            return
        if self.active_anchor is not anchor:
            self.close_submenu()
            self.active_anchor = anchor
            anchor.update()
            self.flyout = Submenu(self, anchor.category)
            child = self.flyout
            left, top, right, bottom = self.placement_area
            center = anchor.mapToGlobal(anchor.rect().center())
            above, below = center.y()-28, center.y()+28
            child.body.activate()
            h = child.sizeHint().height()
            if h <= above-top-16 or above-top >= bottom-below:
                child.placement_area = (left, top, right, min(bottom, max(top+100, above)))
                y = above-h
            else:
                child.placement_area = (left, max(top, min(bottom-100, below)), right, bottom)
                y = below
            child.finish(center.x()-child.width()//2, y, focus=False)
            child.raise_()
        if focus:
            self.flyout.activateWindow()
            next((r for r in self.flyout.rows if r.isEnabled()), self.flyout).setFocus()

    def close_submenu(self):
        self.cancel_pending()
        if self.flyout:
            flyout, self.flyout = self.flyout, None
            self.active_anchor.update()
            self.active_anchor = None
            flyout.close()

    def _sync_menu(self, opened):
        renderer = getattr(self.app, 'renderer', None)
        if renderer and renderer.ready:
            renderer.state(menuOpen=opened)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.ApplicationDeactivate:
            self.close()
        elif kind in (QEvent.MouseButtonPress, QEvent.WindowActivate) and isinstance(obj, QWidget):
            window = obj.window()
            if window is self or window is self.flyout:
                if kind == QEvent.MouseButtonPress and event.button() == Qt.RightButton:
                    self.close()
                    return True
            elif window is not getattr(getattr(self.app, 'renderer', None), 'widget', None):
                # The pet snapshots menuOpen on press and dismisses on release.
                self.close()
        return False

    def closeEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        self.close_submenu()
        if self.timer_strip:
            self.timer_strip.tick.stop()
        if getattr(self.app, 'context_popup', None) is self:
            self.app.context_popup = None
        self._sync_menu(False)
        super().closeEvent(event)
