"""Small native Qt controls shared by the cozy hub. No application state here."""
from pathlib import Path
from desktop_pet.services.motion import CLIPS
from PySide6.QtCore import QTimer, QVariantAnimation, QEasingCurve, Qt, QSize, QRectF
from PySide6.QtGui import QMovie, QLinearGradient, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QStyle, QStylePainter, QStyleOptionButton, QFrame, QLabel, QPushButton, QHBoxLayout,
                              QVBoxLayout, QWidget, QSizePolicy)

BASE = Path(__file__).resolve().parents[2]
INK = '#514363'
ACCENT = '#9776c5'


def icon(name='spark', color='#9174b6'):
    pix = QPixmap(44, 44); pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.scale(2, 2)
    p.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    path = QPainterPath()
    if name == 'home':
        path.moveTo(2, 10); path.lineTo(11, 2); path.lineTo(20, 10)
        path.moveTo(4, 9); path.lineTo(4, 20); path.lineTo(18, 20); path.lineTo(18, 9)
        path.moveTo(8, 20); path.lineTo(8, 13); path.lineTo(14, 13); path.lineTo(14, 20)
        p.drawPath(path)
    elif name in ('clock', 'focus', 'history'):
        p.drawEllipse(QRectF(2, 2, 18, 18)); p.drawLine(11, 5, 11, 11); p.drawLine(11, 11, 16, 14)
    elif name in ('heart', 'interaction'):
        path.moveTo(11, 19); path.cubicTo(-5, 9, 5, -3, 11, 5); path.cubicTo(17, -3, 27, 9, 11, 19); p.drawPath(path)
    elif name in ('tools', 'folder'):
        path.moveTo(2, 7); path.lineTo(2, 4); path.lineTo(9, 4); path.lineTo(12, 7); path.lineTo(20, 7); path.lineTo(20, 19); path.lineTo(2, 19); path.closeSubpath(); p.drawPath(path)
    elif name in ('chart', 'usage'):
        for x,h in [(3,8),(9,16),(15,12)]: p.drawRoundedRect(QRectF(x,20-h,4,h),1,1)
    elif name in ('settings','gear'):
        p.drawEllipse(QRectF(4,4,14,14)); p.drawEllipse(QRectF(8,8,6,6))
        for a,b,c,d in [(11,1,11,4),(11,18,11,21),(1,11,4,11),(18,11,21,11),(4,4,6,6),(16,16,18,18),(4,18,6,16),(16,6,18,4)]:p.drawLine(a,b,c,d)
    elif name in ('close','delete'):
        p.drawLine(5,5,17,17);p.drawLine(17,5,5,17)
    elif name == 'plus':
        p.drawLine(11,3,11,19);p.drawLine(3,11,19,11)
    elif name == 'minimize':
        p.drawLine(4,11,18,11)
    elif name == 'pause':
        p.drawLine(7,4,7,18);p.drawLine(15,4,15,18)
    elif name in ('play','next'):
        path.moveTo(7,3);path.lineTo(18,11);path.lineTo(7,19);path.closeSubpath();p.drawPath(path)
    elif name == 'check':
        p.drawLine(3,11,8,17);p.drawLine(8,17,19,5)
    elif name == 'bell':
        path.moveTo(4,16);path.lineTo(6,12);path.lineTo(6,8);path.cubicTo(6,1,16,1,16,8);path.lineTo(16,12);path.lineTo(18,16);path.closeSubpath();p.drawPath(path);p.drawLine(9,19,13,19)
    elif name == 'edit':
        path.moveTo(3,19);path.lineTo(5,13);path.lineTo(15,3);path.lineTo(19,7);path.lineTo(9,17);path.closeSubpath();p.drawPath(path)
    elif name == 'eye':
        path.moveTo(1,11);path.cubicTo(7,1,15,1,21,11);path.cubicTo(15,21,7,21,1,11);p.drawPath(path);p.drawEllipse(QRectF(8,8,6,6))
    else:
        path.moveTo(11,1);path.lineTo(14,8);path.lineTo(21,11);path.lineTo(14,14);path.lineTo(11,21);path.lineTo(8,14);path.lineTo(1,11);path.lineTo(8,8);path.closeSubpath();p.drawPath(path)
    p.end();pix.setDevicePixelRatio(2)
    return QIcon(pix)


def label(text='', role='', wrap=True):
    obj=QLabel(str(text));obj.setProperty('role',role);obj.setWordWrap(wrap)
    obj.setTextFormat(Qt.TextFormat.PlainText)
    return obj


class HubButton(QPushButton):
    """Move only the painted surface, keeping the layout and hit area stable."""
    def __init__(self, text):
        super().__init__(text)
        self.lift = QVariantAnimation(self)
        self.lift.setDuration(155)
        self.lift.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.lift.valueChanged.connect(lambda _: self.update())
        self.pressed.connect(lambda: self.animate_to(1.0))
        self.released.connect(lambda: self.animate_to(-1.0 if self.underMouse() else 0.0))

    def animate_to(self, offset):
        if self.property('nav'):
            return
        self.lift.stop()
        self.lift.setStartValue(self.lift.currentValue() or 0.0)
        self.lift.setEndValue(offset)
        self.lift.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled():
            self.animate_to(-1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.animate_to(0.0)

    def paintEvent(self, event):
        if self.property('nav'):
            return super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.rect.adjust(0, 1, 0, -1)
        painter = QStylePainter(self)
        painter.translate(0, self.lift.currentValue() or 0.0)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


def button(text, icon='spark', primary=False):
    b=HubButton(str(text));b.setProperty('primary',primary);b.setIcon(globals()['icon'](icon,'#ffffff' if primary else '#9174b6'))
    b.setIconSize(QSize(19,19));b.setMinimumHeight(36);b.setCursor(Qt.CursorShape.PointingHandCursor);b.setAccessibleName(str(text))
    return b


def row(*widgets):
    w=QWidget();l=QHBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(8)
    for obj in widgets:l.addWidget(obj)
    return w


def clear_layout(layout):
    while layout.count():
        item=layout.takeAt(0)
        if item.widget(): item.widget().deleteLater()
        elif item.layout(): clear_layout(item.layout())


def duration(seconds):
    seconds=max(0,int(seconds or 0));h,rem=divmod(seconds,3600);m,s=divmod(rem,60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m:02d}:{s:02d}'


class Card(QFrame):
    def __init__(self,title='',parent=None):
        super().__init__(parent);self.setObjectName('cozyCard')
        self.layout=QVBoxLayout(self);self.layout.setContentsMargins(14,12,14,12);self.layout.setSpacing(8)
        if title:self.layout.addWidget(label(title,'cardTitle'))


class Scene(QWidget):
    """Keep the native WebP decoder active only for a visible character."""
    def __init__(self, kind='home', caption='', compact=False, parent=None):
        super().__init__(parent)
        self.compact = compact
        self.setMinimumHeight(86 if compact else 198)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.caption = label(caption, 'muted' if compact else 'speech')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 8, 125 if compact else 175, 8)
        layout.addStretch()
        if not compact:
            layout.addWidget(label('小汐在这里' if kind == 'interaction' else '欢迎回来', 'hero'))
        layout.addWidget(self.caption)
        layout.addStretch()
        self.poster = QPixmap(str(BASE / 'assets/ui/menu-avatar.png')) if compact else None
        self.movie = None
        self.clip_end = QTimer(self)
        self.clip_end.setSingleShot(True)
        self.clip_end.timeout.connect(lambda: self.play_clip('companion.idle'))
        if not compact:
            self.play_clip('companion.idle')

    def play_clip(self, action_id):
        name = action_id.partition('.')[2]
        if self.compact or (name != 'idle' and name not in CLIPS):
            return
        self.clip_end.stop()
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
        file = 'idle-clean.webp' if name == 'idle' else f'actions/{name}.webp'
        self.movie = QMovie(str(BASE / 'assets/character' / file), parent=self)
        self.movie.frameChanged.connect(self.update_frame)
        self.movie.error.connect(self.movie_error)
        self.animation_error = ''
        if not self.movie.isValid():
            self.movie_error()
            return
        if name != 'idle':
            self.clip_end.start(CLIPS[name][1])
        if self.isVisible() and not self.window().isMinimized():
            self.movie.start()

    def movie_error(self, *_):
        self.clip_end.stop()
        self.animation_error = '动画读取失败\n' + Path(self.movie.fileName()).name
        self.update()

    def update_frame(self, index):
        self.update(max(0, self.width()-245), 0, 245, self.height())

    def showEvent(self, event):
        super().showEvent(event)
        if self.movie and self.movie.isValid():
            self.movie.start()

    def hideEvent(self, event):
        if self.movie:
            self.movie.setPaused(True)
        super().hideEvent(event)

    def paintEvent(self, event):
        dark = getattr(self.window(), 'dark', False)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0, QColor('#302d50' if dark else '#e5e0ff'))
        gradient.setColorAt(1, QColor('#474269' if dark else '#f6eefc'))
        painter.setBrush(gradient)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(self.rect()), 20, 20)
        frame = self.movie.currentPixmap() if self.movie else self.poster
        if getattr(self, 'animation_error', ''):
            painter.setPen(QColor('#b43f57'))
            painter.drawText(self.rect().adjusted(0, 0, -12, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.animation_error)
        elif not frame.isNull():
            h = min(self.height()-8, 275)
            w = h * frame.width() / frame.height()
            right = 30 if self.compact else min(48, self.width() * .045)
            painter.drawPixmap(QRectF(self.width()-w-right, (self.height()-h)/2, w, h),
                               frame, QRectF(frame.rect()))
        painter.end()


class CardColumns(QWidget):
    """Two desktop columns; stack complete cards on small windows."""
    def __init__(self,*cards,breakpoint=760,parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.cards=cards;self.breakpoint=breakpoint;self.columns=0
        self.grid=QGridLayout(self);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(12)
        self.reflow(2)
    def reflow(self,columns):
        if columns==self.columns:return
        self.columns=columns
        for card in self.cards:self.grid.removeWidget(card)
        for i,card in enumerate(self.cards):self.grid.addWidget(card,i//columns,i%columns)
        self.grid.setColumnStretch(0,1);self.grid.setColumnStretch(1,1 if columns==2 else 0)
    def resizeEvent(self,event):
        available=self.window().width()-214 if self.window() is not self else event.size().width()
        self.reflow(2 if available>=self.breakpoint else 1)
        super().resizeEvent(event)
