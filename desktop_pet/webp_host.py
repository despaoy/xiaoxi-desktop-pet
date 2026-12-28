"""Native, in-process pet window. Positions and mouse events use Qt logical pixels."""
from dataclasses import dataclass
from math import hypot

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from desktop_pet.hit_test import CursorHitTest
from desktop_pet.native_frames import AnimationView
from desktop_pet.window_motion import WindowMotion
from desktop_pet.windowing import clamp_to_work_area, pet_work_area


@dataclass
class _Press:
    button: Qt.MouseButton
    start: QPoint
    grip: QPoint
    action: str
    allowed: bool
    moved: bool = False


def _area(screen, width, height):
    a = screen.availableGeometry()
    return pet_work_area(width, height, (a.left(), a.top(), a.right()+1, a.bottom()+1))


class PetWindow(AnimationView):
    def __init__(self, position, size, visible, send):
        super().__init__()
        self._send = send
        self._press = None
        self._drag_mode = 'free'
        self._menu_open = False
        self._passthrough = True
        self._wheel = self._wheel_time = 0
        self.setWindowTitle('小汐 · 桌面伙伴')
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint |
                            Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setCursor(Qt.PointingHandCursor)
        self.motion = WindowMotion(self, visible, self._visibility, self._report)
        self.hit_test = CursorHitTest(self)
        self.resize(*size)
        self._place(QPoint(*position))
        self._visibility(visible)
        self.setVisible(visible)
        app = QApplication.instance()
        for screen in app.screens():
            self._track(screen)
        app.screenAdded.connect(self._track)
        app.screenRemoved.connect(self._screen_removed)

    def _visibility(self, show):
        self.suspend(not show)
        self.hit_test.set_enabled(show and self._passthrough)
        if show:
            self._recheck()

    def _track(self, screen):
        screen.geometryChanged.connect(self._recheck)
        screen.availableGeometryChanged.connect(self._recheck)

    def _screen_removed(self, screen):
        QTimer.singleShot(0, self, self._recheck)

    def _recheck(self):
        self.motion.slide.stop()
        old = self.pos()
        self._place(old)
        if old != self.pos():
            self._report()

    def _place(self, point, screen=None):
        screen = (screen or QApplication.screenAt(point + self.rect().center())
                  or QApplication.screenAt(point) or QApplication.primaryScreen())
        if screen:
            w, h = self.width(), self.height()
            self.move(*clamp_to_work_area(point.x(), point.y(), w, h, _area(screen, w, h)))

    def _report(self):
        self._send('moved', x=self.x(), y=self.y())

    def resize_pet(self, size, position):
        self.motion.slide.stop()
        screen = self.screen()
        target = QPoint(*position)
        w, h = self.width(), self.height()
        if screen and size != (w, h):
            left, top, right, bottom = _area(screen, w, h)
            l, t, r, b = _area(screen, *size)
            if self.x() == left:
                target.setX(l)
            elif self.x() + w == right:
                target.setX(r - size[0])
            if self.y() == top:
                target.setY(t)
            elif self.y() + h == bottom:
                target.setY(b - size[1])
        self.resize(*size)
        self._place(target, screen)
        if self.pos() != QPoint(*position):
            self._report()

    def apply_state(self, data):
        self._menu_open = data.get('menuOpen', self._menu_open)
        self._drag_mode = data.get('dragMode', self._drag_mode)
        if 'custom_clips' in data:
            self.set_library(data['custom_clips'])
        if 'smooth' in data:
            self.set_smooth(data['smooth'])
        self.motion.update(data)
        if 'passthrough' in data:
            self._passthrough = bool(data['passthrough'])
            self.hit_test.set_enabled(self._passthrough and self.motion.visible)
        if not self.motion.visible or data.get('recall'):
            self._cancel()
        if data.get('recall'):
            self.motion.slide.stop()
            screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            if screen:
                _, _, right, bottom = _area(screen, self.width(), self.height())
                self._place(QPoint(right - self.width() - 28, bottom - self.height() - 20), screen)
                self._report()
        if self.motion.visible and data.get('clip'):
            self.play(data['clip'])

    def enterEvent(self, event):
        if not self._press and self.motion.visible:
            self._send('hover')

    def leaveEvent(self, event):
        self._send('leave')

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if (not delta or self._press or self._menu_open or not self.motion.visible
                or not event.modifiers() & Qt.ControlModifier):
            event.ignore()
            return
        if event.timestamp() - self._wheel_time > 250 or self._wheel * delta < 0:
            self._wheel = 0
        self._wheel_time = event.timestamp()
        self._wheel += delta
        if abs(self._wheel) >= 80:
            self._send('grow' if self._wheel > 0 else 'shrink')
            self._wheel = 0

    def mousePressEvent(self, event):
        button = event.button()
        if self._press or not self.motion.visible or button not in (Qt.LeftButton, Qt.MiddleButton, Qt.RightButton):
            return
        self.motion.stop_slide()
        if self._menu_open:
            action = 'dismiss'
        elif button == Qt.RightButton:
            action = 'menu'
        elif button == Qt.MiddleButton:
            action = 'nod'
        else:
            action = 'workbench' if event.modifiers() & Qt.ControlModifier else 'click'
        allowed = action == 'click' and (self._drag_mode == 'free' or
                   self._drag_mode == 'shift' and bool(event.modifiers() & Qt.ShiftModifier))
        point = event.globalPosition().toPoint()
        self._press = _Press(button, point, point - self.pos(), action, allowed)
        self._send('press')
        if button != Qt.RightButton:
            self.set_touch('press' if action == 'click' else '')
            self._send('leave')

    # The navigation controller resolves two consecutive clicks.
    mouseDoubleClickEvent = mousePressEvent

    def mouseMoveEvent(self, event):
        press = self._press
        if not press:
            return
        point = event.globalPosition().toPoint()
        delta = point - press.start
        if not press.moved:
            if hypot(delta.x(), delta.y()) <= 5:
                return
            press.moved = True
            if not press.allowed:
                self.set_touch('')
                return
            self.set_touch('lift')
            self.setCursor(Qt.ClosedHandCursor)
            self.motion.samples.clear()
            self._send('drag_start')
        if press.allowed:
            screen = QApplication.screenAt(point) or self.screen()
            self._place(point - press.grip, screen)
            self.motion.track_drag(screen)

    def mouseReleaseEvent(self, event):
        press = self._press
        if not press or press.button != event.button():
            return
        self.mouseMoveEvent(event)
        self._press = None
        point = event.globalPosition().toPoint()
        if press.moved and press.allowed:
            self.setCursor(Qt.PointingHandCursor)
            self.set_touch('land')
            flick = self.motion.release(QApplication.screenAt(point) or self.screen())
            self._send('pet_flick' if flick else 'pet_drop')
        elif not press.moved:
            if press.action == 'click':
                self.set_touch('tap')
            if press.action == 'menu':
                self._send('menu', x_root=point.x(), y_root=point.y())
            else:
                self._send(press.action)

    def event(self, event):
        if event.type() in (QEvent.UngrabMouse, QEvent.WindowDeactivate, QEvent.Hide):
            self._cancel()
        return super().event(event)

    def _cancel(self):
        press = self._press
        if press:
            self._press = None
            self.set_touch('')
            self.setCursor(Qt.PointingHandCursor)
            if press.moved and press.allowed:
                self.motion.samples.clear()
                self._report()

    def shutdown(self):
        self.motion.fade.stop()
        self.motion.slide.stop()
        self.hit_test.set_enabled(False)
        self.hide()
        super().shutdown()
        self.deleteLater()


class WebPHost:
    def __init__(self, position, size=(330, 345), visible=True, on_event=None):
        self.ready = False
        self.pending_clip = None
        self._on_event = None
        self._closed = False
        self.widget = PetWindow(position, size, visible, self._send)
        self._on_event = on_event
        self.widget.ready.connect(self._ready)
        self.widget.started.connect(lambda name: self._send('action_started', action=name))
        self.widget.failed.connect(lambda error: self._send('error', stage='原生动画', message=error))

    def _send(self, event, **values):
        if self._on_event:
            self._on_event(dict(event=event, **values))

    def _ready(self):
        if not self._closed:
            self.ready = True
            w = self.widget
            self._send('ready', x=w.x(), y=w.y(), hwnd=int(w.winId()))

    def state(self, **values):
        if not self._closed:
            self.widget.apply_state(values)

    def resize(self, size, position):
        if not self._closed:
            self.widget.resize_pet(tuple(map(int, size)), tuple(map(int, position)))

    def close(self):
        if not self._closed:
            self._closed = True
            self._on_event = None
            self.ready = False
            self.widget.shutdown()
