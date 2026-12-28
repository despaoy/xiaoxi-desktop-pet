"""Small in-memory previews, independent of desktop playback."""
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from PySide6.QtCore import QBuffer, QIODevice, QObject, Signal, Slot, Qt, QThreadPool
from PySide6.QtGui import QMovie, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout,
                               QMessageBox, QSizePolicy, QVBoxLayout, QWidget)

from .common import BASE, Card, button, label, row
from ..services.custom_motion import ID, preview_bytes
from ..services.motion import CLIPS
from ..services.workbench import EVENTS


class Preview(QObject):
    ready = Signal(object)

    def load(self, path, fingerprint):
        try:
            if fingerprint is None and getattr(sys, 'frozen', False) and path.stem in CLIPS:
                with ZipFile(BASE / 'assets/ui/motion-previews.zip') as archive:
                    result = (archive.read(path.name), archive.read(path.stem + '.png'),
                              *json.loads(archive.read(path.stem + '.json')))
            else:
                result = preview_bytes(path, fingerprint)
        except Exception:
            result = None
        try:
            self.ready.emit(result)
        except RuntimeError:
            pass  # The Qt application closed while the worker was decoding.


class ClipCard(Card):
    def __init__(self, panel, item):
        super().__init__(margins=(12, 10, 12, 10), spacing=5)
        self.key = key = item['id']
        self.name = item['name']
        self.refs = []
        self.movie = None
        self.poster = label('准备中…', 'muted')
        self.poster.setAlignment(Qt.AlignCenter)
        self.poster.setFixedHeight(104)
        self.layout.addWidget(self.poster)
        self.title = label('', 'cardTitle', False)
        self.title.setToolTip(self.name)
        self.title.setMinimumWidth(0)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.layout.addWidget(self.title)
        self.meta = label(f"{item['ms']/1000:.2f} 秒", 'muted')
        self.layout.addWidget(self.meta)
        self.used = label('', 'muted')
        self.layout.addWidget(self.used)
        self.layout.addStretch()
        self.play = button('桌面播放', 'play')
        self.remove = button('移除', 'close')
        self.layout.addWidget(row(self.play, self.remove))
        if key in CLIPS:
            path = BASE / 'assets/character/actions' / (key + '.webp')
            self.remove.hide()
            self.play.clicked.connect(lambda: panel.owner.dispatch(
                'action.invoke', {'id': 'companion.' + key}, self.play))
        else:
            folder = QApplication.instance().property('motion_dir')
            path = Path(folder) / (key + '.webp') if folder and ID.fullmatch(key) else None
            self.remove.clicked.connect(lambda: self.confirm(panel.owner))
            self.play.clicked.connect(lambda: panel.owner.dispatch('custom.play', {'id': key}, self.play))
        if path:
            task = Preview()
            task.ready.connect(self.loaded)
            panel.pool.start(lambda: task.load(path, item.get('fingerprint')))
        else:
            self.loaded(None)

    def confirm(self, owner):
        refs = '、'.join(self.refs) or '无'
        msg = f'移除「{self.name}」的本地副本？原始文件将保留。\n将解除关联的规则为 {refs}'
        if QMessageBox.question(self, '移除动作', msg, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            owner.dispatch('custom.delete', {'id': self.key}, self.remove)

    @Slot(object)
    def loaded(self, result):
        if not result:
            self.poster.setText('预览不可用')
            return
        data, cover, width, height, frames = result
        self.meta.setText(f'{width} × {height} · {frames} 帧 · {self.meta.text()}')
        self.buffer = QBuffer(self)
        self.buffer.setData(data)
        self.buffer.open(QIODevice.ReadOnly)
        self.image = QPixmap()
        self.image.loadFromData(cover, 'PNG')
        self.image = self.image.scaled(124, 104, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.poster.setPixmap(self.image)
        if self.underMouse() and self.isVisible():
            self.start()

    def start(self):
        if self.movie or not hasattr(self, 'buffer'):
            return
        self.buffer.seek(0)
        self.movie = QMovie(self.buffer, b'webp', self)
        self.movie.setScaledSize(self.image.size())
        self.poster.setMovie(self.movie)
        self.movie.start()

    def enterEvent(self, event):
        self.start()
        super().enterEvent(event)

    def stop(self):
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
            self.poster.setPixmap(self.image)

    def leaveEvent(self, event):
        self.stop()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.title.setText(self.title.fontMetrics().elidedText(self.name, Qt.ElideRight, self.width()-28))


class CustomPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.pool = QThreadPool(self)
        self.destroyed.connect(self.pool.clear)
        self.pool.setMaxThreadCount(2)
        self.cards = {}
        self.arrangement = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.filter = QComboBox()
        self.filter.addItems(['全部动作', '内置动作', '自定义动作', '已关联规则', '未关联规则'])
        self.add = button('导入 WebP', 'folder', True)
        layout.addWidget(row(self.filter, self.add))
        hint = label('AI 视频请先转为透明 WebP · 推荐 416 × 556，0.2～15 秒，≤ 32 MiB。'
                     '导入后在「触发规则」绑定单击、拖动松手或快速甩动。', 'muted')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.status = label('', 'muted')
        layout.addWidget(self.status)
        self.grid = QGridLayout()
        self.grid.setSpacing(10)
        layout.addLayout(self.grid)
        self.empty = label('没有符合条件的动作', 'muted')
        layout.addWidget(self.empty)
        self.add.clicked.connect(self._import)
        self.filter.currentIndexChanged.connect(self.arrange)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入角色动作', '', '透明动画 (*.webp)')
        if path:
            self.filter.setCurrentIndex(2)
            self.owner.dispatch('custom.import', {'path': path}, self.add)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        index = self.filter.currentIndex()
        visible = [card for key, card in self.cards.items() if
                   (True, key in CLIPS, key not in CLIPS, bool(card.refs), not card.refs)[index]]
        columns = max(1, min(3, self.width() // 252, len(visible)))
        if self.arrangement == (columns, visible):
            return
        self.arrangement = columns, visible
        self.empty.setVisible(not visible)
        for card in self.cards.values():
            self.grid.removeWidget(card)
            card.setVisible(card in visible)
        for i, card in enumerate(visible):
            self.grid.addWidget(card, i // columns, i % columns)
        for i in range(3):
            self.grid.setColumnStretch(i, int(i < columns))

    def update_snapshot(self, snapshot):
        state = snapshot.get('custom', {})
        rules = snapshot.get('rules', {})
        items = [dict(id=k, name=name, ms=ms) for k, (name, ms) in CLIPS.items()] + state.get('items', [])
        for key in self.cards.keys() - {item['id'] for item in items}:
            card = self.cards.pop(key)
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        for item in items:
            key = item['id']
            if key not in self.cards:
                self.cards[key] = ClipCard(self, item)
            card = self.cards[key]
            card.refs = [name for event, name in EVENTS.items() if rules.get('bindings', {}).get(event) == key]
            if key in rules.get('pool', []):
                card.refs.append('待机动作池')
            card.used.setText(' · '.join(card.refs) or '未关联规则')
            card.play.setEnabled(bool(rules.get('available')) and not self.owner.is_pending(card.play))
        self.add.setEnabled(not state.get('busy') and not self.owner.is_pending(self.add))
        self.status.setText(state.get('status', ''))
        self.status.setVisible(bool(self.status.text()))
        self.arrange()
