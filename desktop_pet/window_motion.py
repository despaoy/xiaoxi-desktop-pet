"""Window motion uses Qt logical pixels. Only a completed drag can snap."""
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


class WindowMotion:
    def __init__(self, window, visible, emit, report_position):
        self.window = window
        self.requested = bool(visible)
        self.occluded = False
        self.smooth = self.snap = True
        self.emit = emit
        self.report_position = report_position
        self.slide = QPropertyAnimation(window, b'pos', window)
        self.slide.setDuration(145)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.finished.connect(report_position)
        self.fade = QPropertyAnimation(window, b'windowOpacity', window)
        self.fade.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.fade.finished.connect(self._finish_fade)

    @property
    def visible(self):
        return self.requested and not self.occluded

    def release(self, screen):
        self.slide.stop()
        w = self.window
        if self.snap and self.visible and screen:
            bounds = screen.availableGeometry()
            target = QPoint(*snap_target(w.x(), w.y(), w.width(), w.height(),
                                         (bounds.left(), bounds.top(), bounds.right()+1, bounds.bottom()+1)))
            if target != w.pos():
                if self.smooth:
                    self.slide.setStartValue(w.pos())
                    self.slide.setEndValue(target)
                    self.slide.start()
                    return
                w.move(target)
        self.report_position()

    def _finish_fade(self):
        if self.visible:
            self.window.setWindowOpacity(1)
        else:
            self.window.hide()
            self.emit(False)
            self.window.setWindowOpacity(1)

    def update(self, data):
        before = self.visible
        self.snap = data.pop('snap', self.snap)
        self.smooth = data.pop('smooth', self.smooth)
        self.requested = data.pop('visible', self.requested)
        self.occluded = data.pop('occluded', self.occluded)
        sliding = self.slide.state() == QPropertyAnimation.State.Running
        if sliding and (not self.snap or not self.smooth):
            self.slide.stop()
            self.report_position()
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
