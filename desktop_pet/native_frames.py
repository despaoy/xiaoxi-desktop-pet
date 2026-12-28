"""Native WebP playback. One sequential decoder, one pending frame per view."""
from pathlib import Path
from threading import Condition
from time import perf_counter

from PySide6.QtCore import QBuffer, QIODevice, QRectF, QThread, Qt, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QImageReader, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from desktop_pet.services.custom_motion import ID, verified_bytes
from desktop_pet.services.motion import CLIPS

ROOT = Path(__file__).resolve().parent.parent / 'assets' / 'character'
# End-exclusive frame boundaries and milliseconds per frame while returning.
RETURNS = {
    'think': ((30, 10), (124, 2.4), (164, 8.5), (213, 3.4)),
    'wave': ((46, 9), (107, 3.6), (153, 7.5), (192, 4)),
    'nod': ((46, 10), (80, 4)),
}


def _frames(name, item, root=None):
    """Keep the backing device alive until the final dependent frame is decoded."""
    root = ROOT if root is None else Path(root)
    if item is not None:
        source = QBuffer()
        source.setData(verified_bytes(item))
        source.open(QIODevice.ReadOnly)
    elif name in CLIPS:
        source = str(root / 'actions' / (name + '.webp'))
    elif name == 'idle':
        source = str(root / 'idle-clean.webp')
    else:
        raise ValueError('未注册的动作')
    reader = QImageReader(source, b'webp')
    count = reader.imageCount()
    if count < 2 or not reader.supportsAnimation():
        raise ValueError('无法打开 WebP 动画：' + reader.errorString())
    for index in range(count):
        image = reader.read()
        if image.isNull():
            raise ValueError(f'第 {index+1} 帧解码失败：{reader.errorString()}')
        yield index, image, reader.nextImageDelay()


class _Decoder(QThread):
    """A blocked UI never queues a whole clip. A new request interrupts waits."""
    available = Signal()
    ended = Signal(int, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.wake = Condition()
        self.task = self.frame = None
        self.exiting = False
        self.closed = False

    def submit(self, task):
        with self.wake:
            self.task = task
            self.frame = None
            self.exiting = False
            self.wake.notify()

    def take(self):
        with self.wake:
            frame, self.frame = self.frame, None
            self.wake.notify()
            return frame

    @Slot()
    def stop(self):
        with self.wake:
            self.closed = True
            self.task = self.frame = None
            self.wake.notify()
        self.wait()

    def run(self):
        while True:
            with self.wake:
                self.wake.wait_for(lambda: self.closed or self.task is not None)
                if self.closed:
                    return
                task = self.task
            error = ''
            try:
                self._stream(task)
            except Exception as exc:
                error = f'{task[1]} 动画加载失败：{exc}'
            with self.wake:
                if self.task is task:
                    self.task = None
                    self.ended.emit(task[0], error)

    def _stream(self, task):
        serial, name, item = task
        deadline = None
        while True:
            for index, image, delay in _frames(name, item):
                with self.wake:
                    if self.task is not task:
                        return
                    if self.exiting:
                        delay = next((ms for end, ms in RETURNS[name] if index < end), delay)
                    now = perf_counter()
                    if deadline is None or now - deadline > .10:
                        deadline = now
                    # Decode dependent deltas in order, dropping only overdue presentations.
                    if now < deadline + delay / 1000 or index == 0:
                        while self.task is task:
                            left = deadline - perf_counter()
                            if left <= 0 and self.frame is None:
                                break
                            self.wake.wait(left if left > 0 else None)
                        if self.task is not task:
                            return
                        self.frame = serial, index, image
                        self.available.emit()
                    deadline += delay / 1000
            if name != 'idle':
                with self.wake:
                    self.wake.wait_for(lambda: self.task is not task, max(0, deadline - perf_counter()))
                return


_NEUTRAL = (1, 1, 0)
_PRESS = (1.012, .975, 0)
_LIFT = (.995, 1.01, -.016)
# Time in ms, horizontal/vertical scale and lift relative to the canvas.
_TOUCH = {
    'press': ((85, _PRESS),),
    'lift': ((120, _LIFT),),
    'tap': ((0, _PRESS), (122, (.995, 1.012, 0)), (201, (1.002, .996, 0)), (265, _NEUTRAL)),
    'land': ((0, _LIFT), (130, (1.012, .978, 0)), (218, (.998, 1.006, 0)), (295, _NEUTRAL)),
}


class AnimationView(QWidget):
    ready = Signal()
    started = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._library = {}
        self._serial = 0
        self._name = self._next = None
        self._image = self._idle = None
        self._closed = self._paused = False
        self._smooth = True
        self._transform = _NEUTRAL
        self._touch = QVariantAnimation(self)
        self._touch.setStartValue(0.)
        self._touch.valueChanged.connect(self._interpolate)
        self._decoder = _Decoder(self)
        self._decoder.available.connect(self._present)
        self._decoder.ended.connect(self._ended)
        self.destroyed.connect(self._decoder.stop)
        QApplication.instance().aboutToQuit.connect(self._decoder.stop)
        self._decoder.start()
        self._start('idle')

    def _start(self, name):
        self._serial += 1
        self._name, self._next = name, None
        self._decoder.submit((self._serial, name, self._library.get(name)) if name else None)

    def play(self, name):
        if self._paused or self._closed:
            return
        if name != 'idle' and name not in CLIPS and name not in self._library:
            self.failed.emit('未注册的动作')
            return
        if self._idle is None:
            self._next = name
        elif self._name in RETURNS:
            self._next = name
            with self._decoder.wake:
                self._decoder.exiting = True
        elif name != 'idle' or self._name != name:
            self._start(name)

    def set_library(self, items):
        library = {key: dict(item) for key, item in items.items()
                   if isinstance(key, str) and ID.fullmatch(key) and isinstance(item, dict)}
        if self._next in self._library and self._next not in library:
            self._next = None
        if self._name in self._library and self._library[self._name] != library.get(self._name):
            self._start('idle')
        self._library = library

    def suspend(self, paused):
        if self._closed or self._paused == paused:
            return
        self._paused = paused
        if paused:
            self.set_touch('')
            self._next = None
            if self._idle is not None:
                self._start(None)
                self._image = self._idle
        elif self._idle is not None:
            self._start('idle')
            self.update()

    def shutdown(self):
        if not self._closed:
            self._closed = True
            self._touch.stop()
            self._decoder.stop()
            self._image = self._idle = None

    @Slot()
    def _present(self):
        frame = self._decoder.take()
        if self._closed or not frame or frame[0] != self._serial:
            return
        _, index, self._image = frame
        self.update()
        if self._name == 'idle':
            first = self._idle is None
            self._idle = self._image
            if first:
                if self._paused:
                    self._start(None)
                elif self._next and self._next != 'idle':
                    self._start(self._next)
                self.ready.emit()
        elif index == 0:
            self.started.emit(self._name)

    @Slot(int, str)
    def _ended(self, serial, error):
        if self._closed or serial != self._serial:
            return
        if error:
            self._start(None)
            self.failed.emit(error)
        else:
            self._start(self._next or 'idle')

    def set_smooth(self, enabled):
        self._smooth = enabled
        if not enabled:
            self.set_touch('')

    def set_touch(self, pose):
        self._touch.stop()
        if not self._smooth or pose not in _TOUCH:
            self._transform = _NEUTRAL
            self.update()
            return
        keys = _TOUCH[pose]
        self._keys = ((0, self._transform),) + keys if keys[0][0] else keys
        duration = keys[-1][0]
        self._touch.setDuration(duration)
        self._touch.setEndValue(float(duration))
        self._touch.start()

    def _interpolate(self, ms):
        for (a, start), (b, end) in zip(self._keys, self._keys[1:]):
            if ms <= b:
                t = (ms - a) / (b - a)
                t = t * t * (3 - 2*t)
                self._transform = tuple(x+(y-x)*t for x, y in zip(start, end))
                self.update()
                break

    def paintEvent(self, event):
        if self._image is None:
            return
        image = self._image
        w, h = self.width(), self.height()
        ratio = min(w / image.width(), h / image.height())
        iw, ih = image.width()*ratio, image.height()*ratio
        sx, sy, lift = self._transform
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.translate(w/2, h*(.90 + lift))
            painter.scale(sx, sy)
            painter.drawImage(QRectF(-iw/2, h*.1 - ih, iw, ih), image)
