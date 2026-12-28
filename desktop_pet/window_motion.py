"""Window motion uses Qt logical pixels. Only a completed drag can snap."""
from collections import deque
from math import hypot
from time import monotonic

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation

from desktop_pet.windowing import clamp_to_work_area, pet_work_area


def snap_target(x, y, width, height, area, threshold=20):
    area = pet_work_area(width, height, area)
    x, y = clamp_to_work_area(x, y, width, height, area)
    left, top, right, bottom = area

    def align(value, low, high):
        nearest = min((low, max(low, high)), key=lambda edge: abs(edge - value))
        return nearest if abs(value - nearest) <= threshold else value

    return align(x, left, right - width), align(y, top, bottom - height)


def flick_offset(samples, now):
    """Project a short glide from deliberate, sustained flicks only."""
    if len(samples) < 3 or now - samples[-1][0] > .045:
        return QPoint()
    start, first = samples[0]
    delta = samples[-1][1] - first
    elapsed = now - start
    if elapsed < .024 or elapsed > .100:
        return QPoint()
    distance = hypot(delta.x(), delta.y())
    speed = distance / elapsed
    if speed <= 900:
        return QPoint()
    # Soft onset, with a hard cap so the character stays within easy reach.
    return delta * (min(86, (speed - 900) * .065) / distance)


class WindowMotion:
    def __init__(self, window, visible, emit, report_position):
        self.window = window
        self.requested = bool(visible)
        self.occluded = False
        self.smooth = self.snap = True
        self.emit = emit
        self.report_position = report_position
        self.slide = QPropertyAnimation(window, b'pos', window)
        self.samples = deque(maxlen=64)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.finished.connect(report_position)
        self.fade = QPropertyAnimation(window, b'windowOpacity', window)
        self.fade.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.fade.finished.connect(self._finish_fade)

    @property
    def visible(self):
        return self.requested and not self.occluded

    def stop_slide(self):
        if self.slide.state() == QPropertyAnimation.State.Running:
            self.slide.stop()
            self.report_position()

    def track_drag(self, screen):
        now = monotonic()
        if screen != getattr(self, '_drag_screen', None):
            self.samples.clear()
            self._drag_screen = screen
        while self.samples and now - self.samples[0][0] > .090:
            self.samples.popleft()
        point = self.window.pos()
        if not self.samples or self.samples[-1][1] != point:
            self.samples.append((now, point))

    def release(self, screen):
        self.slide.stop()
        w = self.window
        offset = flick_offset(self.samples, monotonic()) if self.smooth else QPoint()
        self.samples.clear()
        if self.visible and screen and (self.snap or not offset.isNull()):
            bounds = screen.availableGeometry()
            area = (bounds.left(), bounds.top(), bounds.right()+1, bounds.bottom()+1)
            end = w.pos() + offset
            target = QPoint(*snap_target(end.x(), end.y(), w.width(), w.height(), area,
                                         threshold=20 if self.snap else 0))
            if target != w.pos():
                if self.smooth:
                    self.slide.setDuration(145 if offset.isNull() else 190)
                    self.slide.setStartValue(w.pos())
                    self.slide.setEndValue(target)
                    self.slide.start()
                    return not offset.isNull()
                w.move(target)
        self.report_position()
        return False

    def _finish_fade(self):
        if self.visible:
            self.window.setWindowOpacity(1)
        else:
            self.window.hide()
            self.emit(False)
            self.window.setWindowOpacity(1)

    def update(self, data):
        before = self.visible
        old_snap = self.snap
        self.snap = data.pop('snap', self.snap)
        self.smooth = data.get('smooth', self.smooth)
        self.requested = data.pop('visible', self.requested)
        self.occluded = data.pop('occluded', self.occluded)
        if old_snap != self.snap or not self.smooth or not self.visible:
            self.stop_slide()
        if before == self.visible:
            if not self.smooth and self.fade.state() == QPropertyAnimation.State.Running:
                self.fade.stop()
                self._finish_fade()
            return
        self.fade.stop()
        w = self.window
        if self.visible:
            self.emit(True)
            if not w.isVisible():
                w.setWindowOpacity(0 if self.smooth else 1)
                w.show()
        if not self.smooth:
            self._finish_fade()
            return
        value = w.windowOpacity()
        end = 1.0 if self.visible else 0.0
        self.fade.setDuration(max(1, round(abs(end-value) * (160 if self.visible else 125))))
        self.fade.setStartValue(value)
        self.fade.setEndValue(end)
        self.fade.start()
