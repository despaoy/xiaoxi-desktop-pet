"""Paper figures. Redraw the selected observations on a print canvas, with no screenshots."""
from math import isfinite
from pathlib import Path

from PySide6.QtCore import QIODevice, QMarginsF, QPointF, QRectF, QSaveFile, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPainterPath, QPdfWriter, QPen
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QFileDialog, QMessageBox

from .menu import menu_font
from .training_chart import _text

_WIDTH, _HEIGHT = 840, 510
_FORMATS = ('PNG (*.png)', 'SVG (*.svg)', 'PDF (*.pdf)')


def _visible(points, a, b):
    # Keep segment boundaries when zooming hides a per-epoch step reset.
    previous = None
    for x, y in points:
        if a <= x <= b and isfinite(y):
            yield x, y, previous is None or x < previous
            previous = x
        else:
            previous = None


def _draw(p, panel):
    # Exclude off-screen samples from both the figure and its scale.
    a, b = panel['extent']
    lines = []
    for name, color, points in panel['series']:
        visible = list(_visible(points, a, b))
        if visible:
            ink = QColor(color)
            lines.append((name, ink.darker(165) if ink.lightness() > 155 else ink, visible))
    if not lines:
        raise ValueError('当前范围内没有可导出的记录，请调整缩放范围或切换指标。')

    p.setFont(menu_font())
    p.fillRect(QRectF(0, 0, _WIDTH, _HEIGHT), Qt.white)
    title = panel['title'] + (f"  ({panel['unit']})" if panel['unit'] else '')
    _text(p, QRectF(32, 14, 776, 30), title, 20, '#172138', True)
    for i, (name, color, _) in enumerate(lines):
        x, y = 34 + 394 * (i % 2), 64 + 26 * (i // 2)
        p.setPen(QPen(color, 3))
        p.drawLine(x, y, x + 25, y)
        _text(p, QRectF(x + 35, y - 12, 348, 24), name, 14, '#25334c')

    ys = [y for _, _, points in lines for _, y, _ in points]
    lo, hi = min(ys), max(ys)
    left, right, top, bottom = 114, 772, 122, 426

    def px(x):
        return left + (right-left) * ((x-a)/(b-a) if a != b else .5)

    def py(y):
        # Halve first so opposite extreme finite values do not overflow.
        span = hi/2 - lo/2
        return bottom - (bottom-top) * ((y/2-lo/2)/span if span else .5)

    ink = '#354660'
    for t in ((0, .25, .5, .75, 1) if lo != hi else (.5,)):
        y = bottom - (bottom-top) * t
        p.setPen(QPen(QColor('#dce2eb'), 1))
        p.drawLine(QPointF(left, y), QPointF(right, y))
        _text(p, QRectF(3, y-11, left-15, 22), f'{lo*(1-t)+hi*t:.6g}', 13, ink, align=Qt.AlignRight)
    p.setPen(QPen(QColor(ink), 1))
    p.drawLine(left, top, left, bottom)
    p.drawLine(left, bottom, right, bottom)
    divisions = 3 if max(len(str(a)), len(str(b))) > 10 else 6
    for x in dict.fromkeys(a + (b-a)*i//divisions for i in range(divisions+1)):
        _text(p, QRectF(px(x)-66, bottom+7, 132, 24), x, 13, ink, align=Qt.AlignCenter)
    _text(p, QRectF(left, bottom+38, right-left, 26), panel['axis'], 15, ink, True, Qt.AlignCenter)

    for _, color, points in lines:
        path = QPainterPath()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for i, (x, y, start) in enumerate(points):
            pos = QPointF(px(x), py(y))
            if start:
                path.moveTo(pos)
            else:
                path.lineTo(pos)
            if len(points) <= 80 or start or i == len(points)-1:
                p.drawEllipse(pos, 3, 3)
        p.strokePath(path, QPen(color, 2.2))


def save_figure(path, panels):
    if not 1 <= len(panels) <= 2:
        raise ValueError('请选择一至两个指标。')
    size = QSize(_WIDTH, len(panels)*_HEIGHT)
    suffix = Path(path).suffix.lower()
    if suffix not in ('.svg', '.pdf', '.png'):
        raise ValueError('请选择 PNG、SVG 或 PDF 格式。')
    stream = QSaveFile(str(path))
    if not stream.open(QIODevice.WriteOnly):
        raise OSError(stream.errorString())
    if suffix == '.svg':
        device = QSvgGenerator()
        device.setOutputDevice(stream)
        device.setSize(size)
        device.setViewBox(QRectF(0, 0, size.width(), size.height()))
        device.setResolution(100)
    elif suffix == '.pdf':
        device = QPdfWriter(stream)
        device.setResolution(100)
        device.setPageSize(QPageSize(QSizeF(size)*.254, QPageSize.Millimeter))
        device.setPageMargins(QMarginsF())
    else:
        device = QImage(size*3, QImage.Format_RGB32)
        device.setDotsPerMeterX(11811)
        device.setDotsPerMeterY(11811)
    with QPainter(device) as painter:
        if not painter.isActive():
            raise OSError('无法初始化绘图设备。')
        painter.setRenderHint(QPainter.Antialiasing)
        if suffix == '.png':
            painter.scale(3, 3)
        for panel in panels:
            _draw(painter, panel)
            painter.translate(0, _HEIGHT)
    if suffix == '.png' and not device.save(stream, 'PNG'):
        raise OSError('PNG 编码失败。')
    del device
    if not stream.commit():
        raise OSError(stream.errorString())


def export_dialog(parent, panels):
    path, selected = QFileDialog.getSaveFileName(parent, '导出当前曲线', 'training', ';;'.join(_FORMATS))
    if not path:
        return
    if not Path(path).suffix:
        path += '.' + selected[:3].lower()
        if Path(path).exists() and QMessageBox.question(
                parent, '确认替换', '同名文件已存在，是否替换？', QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
    try:
        save_figure(path, panels)
    except (OSError, ValueError) as exc:
        QMessageBox.warning(parent, '导出失败', str(exc))
