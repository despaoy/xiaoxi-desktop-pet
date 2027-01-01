"""Small native Qt controls shared by the cozy hub. No application state here."""
from functools import lru_cache
from pathlib import Path
from desktop_pet.services.motion import CLIPS
from PySide6.QtCore import QEvent, QPointF, QSignalBlocker, QTimer, QVariantAnimation, QEasingCurve, Qt, QSize, QRectF
from PySide6.QtGui import QMovie, QLinearGradient, QRadialGradient, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QStyle, QStylePainter, QStyleOptionButton, QFrame, QGraphicsDropShadowEffect, QLabel, QPushButton, QHBoxLayout,
                              QVBoxLayout, QWidget, QSizePolicy)

BASE = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=64)
def _button_icon(name, color):
    pix = QPixmap(44, 44); pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.scale(2, 2)
    p.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    path = QPainterPath()
    if name == 'home':
        path.moveTo(2, 10); path.lineTo(11, 2); path.lineTo(20, 10)
        path.moveTo(4, 9); path.lineTo(4, 20); path.lineTo(18, 20); path.lineTo(18, 9)
        path.moveTo(8, 20); path.lineTo(8, 13); path.lineTo(14, 13); path.lineTo(14, 20)
        p.drawPath(path)
    elif name == 'search':
        p.drawEllipse(QRectF(3, 3, 12, 12))
        p.drawLine(14, 14, 20, 20)
    elif name == 'sun':
        p.drawEllipse(QRectF(6, 6, 10, 10))
        for i in range(8):
            p.translate(11, 11)
            p.rotate(45)
            p.translate(-11, -11)
            p.drawLine(11, 1, 11, 3)
    elif name == 'lab':
        path.moveTo(8, 2); path.lineTo(14, 2)
        path.moveTo(9, 2); path.lineTo(9, 9); path.lineTo(3, 18)
        path.quadTo(2, 20, 5, 20); path.lineTo(17, 20)
        path.quadTo(20, 20, 19, 18); path.lineTo(13, 9); path.lineTo(13, 2)
        path.moveTo(7, 13); path.lineTo(15, 13)
        p.drawPath(path)
    elif name == 'moon':
        path.moveTo(16, 3)
        path.cubicTo(1, -1, -3, 19, 11, 20)
        path.quadTo(18, 20, 20, 13)
        path.cubicTo(12, 16, 9, 6, 16, 3)
        p.drawPath(path)
    elif name == 'grid':
        for x in (2, 12):
            for y in (2, 12):
                p.drawRoundedRect(QRectF(x, y, 7, 7), 1.5, 1.5)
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
    elif name == 'stop':
        p.drawRoundedRect(QRectF(4,4,14,14),2,2)
    elif name == 'edit':
        path.moveTo(3,19); path.lineTo(4,14); path.lineTo(15,3); path.lineTo(19,7)
        path.lineTo(8,18); path.closeSubpath(); p.drawPath(path)
        p.drawLine(12,6,16,10)
    elif name == 'trash':
        p.drawLine(3,5,19,5); p.drawLine(8,2,14,2)
        p.drawRoundedRect(QRectF(5,5,12,15),2,2)
        p.drawLine(9,9,9,16); p.drawLine(13,9,13,16)
    elif name == 'pause':
        p.drawLine(7,4,7,18);p.drawLine(15,4,15,18)
    elif name in ('play','next'):
        path.moveTo(7,3);path.lineTo(18,11);path.lineTo(7,19);path.closeSubpath();p.drawPath(path)
    elif name == 'check':
        p.drawLine(3,11,8,17);p.drawLine(8,17,19,5)
    elif name == 'bell':
        path.moveTo(4,16);path.lineTo(6,12);path.lineTo(6,8);path.cubicTo(6,1,16,1,16,8);path.lineTo(16,12);path.lineTo(18,16);path.closeSubpath();p.drawPath(path);p.drawLine(9,19,13,19)
    elif name == 'terminal':
        p.drawRoundedRect(QRectF(1, 3, 20, 16), 3, 3)
        p.drawLine(5, 8, 8, 11); p.drawLine(8, 11, 5, 14); p.drawLine(11, 14, 16, 14)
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
        self.lift = None
        self.pressed.connect(lambda: self.animate_to(1.0))
        self.released.connect(lambda: self.animate_to(-1.0 if self.underMouse() else 0.0))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.property('primary') or self.graphicsEffect() is not None:
            return
        effect = QGraphicsDropShadowEffect(self)
        effect.setBlurRadius(14)
        effect.setOffset(0, 3)
        effect.setEnabled(self.isEnabled())
        self.setGraphicsEffect(effect)
        host = self.window()
        while host.parentWidget() and not hasattr(host, 'palette_changed'):
            host = host.parentWidget().window()
        if hasattr(host, 'palette_changed'):
            host.palette_changed.connect(self.refresh_glow)
        self.refresh_glow(getattr(host, 'dark', False), getattr(host, 'mode', '') == 'research')

    def refresh_glow(self, dark, research):
        if research:
            color = QColor(71, 102, 213, 95) if dark else QColor(79, 123, 255, 105)
        else:
            color = QColor(122, 104, 240, 85) if dark else QColor(139, 123, 255, 95)
        self.graphicsEffect().setColor(color)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            effect = self.graphicsEffect()
            if effect is not None:
                effect.setEnabled(self.isEnabled())

    def animate_to(self, offset):
        if self.property('nav'):
            return
        if self.lift is None:
            if not offset:
                return
            self.lift = QVariantAnimation(self)
            self.lift.setDuration(120)
            self.lift.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.lift.valueChanged.connect(lambda _: self.update())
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
        if self.lift is not None:
            painter.translate(0, self.lift.currentValue() or 0.0)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


def button(text, icon='spark', primary=False):
    b = HubButton(str(text))
    b.setProperty('primary', primary)
    b.setIcon(_button_icon(icon, '#ffffff' if primary else '#797aa4'))
    b.setIconSize(QSize(19, 19))
    b.setMinimumHeight(36)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAccessibleName(str(text))
    return b


def set_checked(control, value):
    with QSignalBlocker(control):
        control.setChecked(bool(value))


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


# Shared shadow stops avoid a full-size pixel cache per card.
_CARD_SHADOWS = (
    tuple(QColor(108, 86, 190, i) for i in range(6, 0, -1)),
    tuple(QColor(0, 0, 0, round(i * 1.6)) for i in range(6, 0, -1)),
)


class Card(QFrame):
    def __init__(self,title='',parent=None, *, margins=(18,15,18,15), spacing=10, bare=False):
        super().__init__(parent);self.setObjectName('cozyCard')
        self.setProperty('painted', not bare)
        left, top, right, bottom = margins
        self.layout=QVBoxLayout(self)
        self.layout.setContentsMargins(left+4,top+2,right+4,bottom+(2 if bare else 8))
        self.layout.setSpacing(spacing)
        if title:self.layout.addWidget(label(title,'cardTitle'))

    def paintEvent(self, event):
        if not self.property('painted'):
            super().paintEvent(event)
            return
        dark = getattr(self.window(), 'dark', False)
        body = QRectF(self.rect()).adjusted(4, 2, -4, -8)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        shadow = body.translated(0, 3)
        for i, color in enumerate(_CARD_SHADOWS[dark], 1):
            p.setBrush(color)
            p.drawRoundedRect(shadow.adjusted(-i, -i, i, i), 20, 20)
        fill = QLinearGradient(body.topLeft(), body.bottomLeft())
        if dark:
            fill.setColorAt(0, QColor(46, 50, 78, 200))
            fill.setColorAt(1, QColor(34, 38, 60, 170))
        else:
            fill.setColorAt(0, QColor(255, 255, 255, 205))
            fill.setColorAt(1, QColor(255, 255, 255, 150))
        edge = QLinearGradient(body.topLeft(), body.bottomLeft())
        if dark:
            edge.setColorAt(0, QColor(255, 255, 255, 42))
            edge.setColorAt(1, QColor(255, 255, 255, 8))
        else:
            edge.setColorAt(0, QColor(255, 255, 255, 235))
            edge.setColorAt(1, QColor(255, 255, 255, 70))
        p.setBrush(fill)
        p.setPen(QPen(edge, 1))
        p.drawRoundedRect(body, 20, 20)
        p.end()


def aurora(width, height, ratio, dark, research):
    """Paint the translucent pastel aurora backdrop once per size and theme."""
    result = QPixmap(round(width * ratio), round(height * ratio))
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0, 0, width, height)
    base = QLinearGradient(0, 0, width, height)
    if research:
        stops = ('#161c30', '#1a2036', '#1c1f33') if dark else ('#eef3ff', '#f3f0ff', '#f5f9ff')
    else:
        stops = ('#1a1b30', '#221d36', '#281f33') if dark else ('#f4f0ff', '#fdf2f8', '#fff5ee')
    base.setColorAt(0, QColor(stops[0]))
    base.setColorAt(0.55, QColor(stops[1]))
    base.setColorAt(1, QColor(stops[2]))
    p.fillRect(rect, base)
    if research:
        orbs = (
            (.85, .08, .45, '#2c4a8a', 80), (.08, .92, .50, '#2a3f6e', 60),
            (.62, .62, .35, '#3b3a7a', 50), (.15, .10, .30, '#23406e', 50),
        ) if dark else (
            (.85, .08, .45, '#b8ccff', 140), (.08, .92, .50, '#cfe0ff', 120),
            (.62, .62, .35, '#d8d0ff', 80), (.15, .10, .30, '#e0ecff', 80),
        )
    else:
        orbs = (
            (.85, .08, .45, '#5b4bb0', 90), (.08, .92, .50, '#7a4a6a', 70),
            (.62, .62, .35, '#6b3f7a', 60), (.15, .10, .30, '#2f3f7a', 60),
        ) if dark else (
            (.85, .08, .45, '#c8b8ff', 150), (.08, .92, .50, '#ffd3b8', 130),
            (.62, .62, .35, '#ffc2dc', 90), (.15, .10, .30, '#d9e4ff', 90),
        )
    for fx, fy, fr, hex_color, alpha in orbs:
        center = QPointF(width * fx, height * fy)
        grad = QRadialGradient(center, width * fr)
        c = QColor(hex_color)
        c.setAlpha(alpha)
        grad.setColorAt(0, c)
        c.setAlpha(0)
        grad.setColorAt(1, c)
        p.fillRect(rect, grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 70 if dark else 120))
    for fx, fy, r in ((.12, .07, 4), (.28, .16, 3), (.52, .06, 5), (.71, .14, 3.5),
                      (.88, .22, 4.5), (.39, .30, 2.5), (.94, .09, 3)):
        p.save()
        p.translate(width * fx, height * fy)
        star = QPainterPath()
        star.moveTo(0, -r)
        star.quadTo(0, 0, r, 0)
        star.quadTo(0, 0, 0, r)
        star.quadTo(0, 0, -r, 0)
        star.quadTo(0, 0, 0, -r)
        p.drawPath(star)
        p.restore()
    p.end()
    return result


def landscape(width, height, ratio, dark, period=1):
    """Paint the static scenery once at the monitor's physical resolution."""
    result = QPixmap(round(width*ratio), round(height*ratio))
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    frame = QPainterPath()
    frame.addRoundedRect(QRectF(0, 0, width, height), 22, 22)
    p.setPen(Qt.PenStyle.NoPen)
    sky = QLinearGradient(0, 0, 0, height)
    palette = (
        ('#282954', '#726599', '#d89cae'),
        ('#96c9f5', '#d3e5ff', '#fff2cf'),
        ('#acabea', '#fed4d9', '#ffe1af'),
    )[period]
    if dark and period:
        palette = ('#293363', '#59669b', '#e6b4bb')
    for t, color in zip((0, .6, 1), palette):
        sky.setColorAt(t, QColor(color))
    p.fillRect(frame.boundingRect(), sky)
    center = QPointF(width*.67, height*.37)
    halo = QRadialGradient(center, height*.45)
    halo.setColorAt(0, QColor(255, 247, 213, 175))
    halo.setColorAt(1, QColor(255, 245, 220, 0))
    p.fillRect(frame.boundingRect(), halo)
    p.setBrush(QColor('#fff6df'))
    p.drawEllipse(center, height*.104, height*.104)
    p.setBrush(QColor(255,250,227,240 if period == 0 else 115))
    for x, y, r in ((.42,.21,4),(.61,.17,3),(.53,.43,6),(.76,.29,4),(.92,.19,6),(.97,.43,3),(.35,.62,3)):
        p.save()
        p.translate(x*width, y*height)
        star = QPainterPath()
        star.moveTo(0,-r)
        star.quadTo(0,0,r,0)
        star.quadTo(0,0,0,r)
        star.quadTo(0,0,-r,0)
        star.quadTo(0,0,0,-r)
        p.drawPath(star)
        p.restore()
    p.scale(width / 900, height / 240)
    for x, y, scale in ((460,78,.8),(736,108,1.3),(302,51,.45)):
        p.save()
        p.translate(x,y)
        p.scale(scale,scale)
        path = QPainterPath()
        path.moveTo(-76,0)
        path.cubicTo(-58,-5,-53,-12,-41,-9)
        path.cubicTo(-22,-34,2,-30,13,-14)
        path.cubicTo(31,-20,39,-3,85,0)
        p.fillPath(path,QColor(255,252,251,35 if dark else 108))
        p.restore()
    ranges = [
        (('#595487','#c3bce8'), (0,165), [(230,76,320,171,418,145),(505,120,500,98,565,134),(665,181,742,72,900,120)]),
        (('#464374','#a5addd'), (0,185), [(180,120,350,194,447,159),(565,119,575,192,680,143),(791,92,807,147,900,129)]),
        (('#35375f','#858fc7'), (0,175), [(230,160,331,202,465,178),(651,146,625,211,772,154),(818,137,841,163,900,140)])]
    for colors, start, segments in ranges:
        path = QPainterPath()
        path.moveTo(*start)
        for curve in segments:
            path.cubicTo(*curve)
        path.lineTo(900,240)
        path.lineTo(0,240)
        p.fillPath(path,QColor(colors[0 if dark else 1]))
    lake=QLinearGradient(0,183,0,240)
    lake.setColorAt(0,QColor('#786890' if dark else '#f3dbee'))
    lake.setColorAt(1,QColor('#343960' if dark else '#9fb8ee'))
    p.fillRect(QRectF(0,183,900,57),lake)
    p.setBrush(QColor(255,248,219,155))
    for x,y,w in [(587,186,33),(571,190,44),(605,194,34),(581,198,30),(562,202,22),(594,209,54),(542,221,73),(621,228,21),(478,200,24),(437,212,32)]:
        p.drawRoundedRect(QRectF(x,y,w,1.7),.85,.85)
    # Pine silhouettes in the foreground anchor the reflected light on the water.
    for x, y, size in ((364,215,21),(384,214,34),(398,220,17),(419,223,28),
                       (439,226,12),(726,211,22),(742,213,35),(849,201,26),
                       (867,196,47),(880,191,37),(896,189,64)):
        p.save()
        p.translate(x, y)
        p.scale(size, size)
        tree = QPainterPath()
        for side in (1, -1):
            tree.moveTo(0, -1)
            for n in range(3):
                tree.lineTo(side*(.16 + n*.05), -.60 + n*.24)
                tree.lineTo(side*.06, -.64 + n*.24)
            tree.lineTo(side*.035, 0)
            tree.lineTo(0, 0)
        p.fillPath(tree, QColor('#3b3a65' if dark else '#7377ab'))
        p.restore()
    bank = QPainterPath()
    bank.moveTo(0,204)
    bank.cubicTo(300,193,396,199,505,240)
    bank.lineTo(0,240)
    bank.moveTo(654,240)
    bank.cubicTo(720,188,813,220,900,173)
    bank.lineTo(900,240)
    p.fillPath(bank, QColor('#343456' if dark else '#7676ac'))
    p.resetTransform()
    veil=QLinearGradient(0,0,width*.71,0)
    tone=QColor('#272742' if dark else '#f6f0ff')
    for t,alpha in (((0,215),(.46,170),(.78,70),(1,0)) if dark else ((0,200),(.46,150),(.78,60),(1,0))):
        tone.setAlpha(alpha)
        veil.setColorAt(t,tone)
    p.fillRect(frame.boundingRect(), veil)
    # Bleed the bottom edge smoothly into the aurora background.
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    fade = QLinearGradient(0, 0, 0, height)
    fade.setColorAt(0, QColor(0, 0, 0, 255))
    fade.setColorAt(0.62, QColor(0, 0, 0, 255))
    fade.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(frame.boundingRect(), fade)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    # Round the illustration in one pass to avoid layered fringes on the corners.
    p.setCompositionMode(QPainter.CompositionMode_Clear)
    corners = QPainterPath()
    corners.addRect(frame.boundingRect())
    corners.addPath(frame)
    p.fillPath(corners, Qt.black)
    p.end()
    return result


class Scene(QWidget):
    """Keep the native WebP decoder active only for a visible character."""
    def __init__(self, kind='home', caption='', parent=None):
        super().__init__(parent)
        self.setMinimumHeight(198)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.caption = label(caption, 'speech')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 12, 200, 12)
        layout.setSpacing(8)
        layout.addStretch()
        self.kicker = label('动作互动' if kind == 'interaction' else '今日概览', 'eyebrow')
        layout.addWidget(self.kicker)
        self.period = 1
        self.heading = label('小汐在这里' if kind == 'interaction' else '欢迎回来', 'hero')
        layout.addWidget(self.heading)
        layout.addWidget(self.caption)
        layout.addStretch()
        self.movie = None
        self.clip_end = QTimer(self)
        self.clip_end.setSingleShot(True)
        self.clip_end.timeout.connect(lambda: self.play_clip('companion.idle'))
        self.play_clip('companion.idle')

    def set_moment(self, snapshot, *, greet=True):
        from datetime import datetime
        try:
            hour = datetime.fromisoformat(snapshot.get('now', '')).hour
        except (TypeError, ValueError):
            hour = datetime.now().hour
        period = 1 if 6 <= hour < 16 else 2 if 16 <= hour < 19 else 0
        if self.period != period:
            self.period = period
            self.update()
        if not greet:
            return
        timer = snapshot.get('timer') or {}
        if timer.get('paused'):
            greeting = '歇一会儿吧'
        elif timer:
            greeting = '休息一下吧' if timer.get('kind') == '休息' else '静静陪你专注'
        elif snapshot.get('todos') and all(t.get('done') for t in snapshot['todos']):
            greeting = '待办都完成啦'
        else:
            greeting = '早上好' if 6 <= hour < 12 else '下午好' if 12 <= hour < 18 else '晚上好'
        self.heading.setText(greeting)

    def play_clip(self, action_id):
        name = action_id.partition('.')[2]
        if name != 'idle' and name not in CLIPS:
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
        self.update(max(0, self.width()-260), 0, 260, self.height())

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
        key = (self.width(), self.height(), self.devicePixelRatioF(), dark, self.period)
        if getattr(self, '_sky_key', None) != key:
            self._sky = landscape(*key)
            self._sky_key = key
        painter.drawPixmap(0, 0, self._sky)
        frame = self.movie.currentPixmap()
        if getattr(self, 'animation_error', ''):
            painter.setPen(QColor('#b43f57'))
            painter.drawText(self.rect().adjusted(0, 0, -12, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.animation_error)
        elif not frame.isNull():
            h = min(self.height()-8, 275)
            w = h * frame.width() / frame.height()
            right = min(48, self.width() * .045)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(43, 31, 81, 60))
            painter.drawEllipse(QRectF(self.width()-w*.80-right, self.height()/2+h*.365, w*.6, h*.062))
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
