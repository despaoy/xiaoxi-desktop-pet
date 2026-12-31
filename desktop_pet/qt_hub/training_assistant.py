"""One-shot assistant. Keep credentials and pasted code inside the dialog process."""
import os
import queue
import threading
import uuid

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLineEdit, QPlainTextEdit, QVBoxLayout

from ..services.training_ai import candidate, generate, infer_mapping, prompt, recording_patch
from .common import button, label, row


def _request(out, code, key, patch):
    try:
        out.put((generate(code, key, patch=patch), ''))
    except ValueError as exc:
        out.put(('', str(exc)))
    except Exception:
        out.put(('', '无法连接 DeepSeek，请检查网络或改用复制提示词。'))


class Assistant(QDialog):
    def __init__(self, editor=None, parent=None):
        super().__init__(editor if editor is not None else parent)
        self.patch = editor is None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.editor = editor
        self.setWindowTitle('DeepSeek · 生成日志补丁' if self.patch else 'DeepSeek · 实验接入')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        if self.patch:
            self.local = button('本地识别并预览 SDK')
            self.local.clicked.connect(self._local)
            self.sdk = QCheckBox('使用 SDK')
            layout.addWidget(row(label('Python 接入', 'cardTitle'), self.sdk, self.local))
        else:
            layout.addWidget(label('从训练代码识别监控指标', 'cardTitle'))
        advice = label('仅点击发送时向 DeepSeek 提交下方代码及要求，可能计费。请先移除凭据和敏感数据。', 'muted')
        advice.setWordWrap(True)
        layout.addWidget(advice)
        self.code = QPlainTextEdit()
        self.code.setPlaceholderText('粘贴训练循环、评估和保存代码，尤其是 print、logger、写文件的部分。可注明想跟踪的指标。')
        layout.addWidget(self.code, 3)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText('已配置环境密钥，可临时覆盖' if os.getenv('DEEPSEEK_API_KEY') else '临时 API Key · 不保存')
        self.send = button('发送代码并生成', primary=True)
        self.copy = button('复制提示词')
        self.actions_row = row(self.key, self.send, self.copy)
        layout.addWidget(self.actions_row)
        self.heading = label('变量映射' if self.patch else '配置预览', 'cardTitle')
        layout.addWidget(self.heading)
        self.hint = label('没有密钥？复制提示词到 DeepSeek 网页版，将返回的 JSON 粘贴到这里。', 'muted')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.output = QPlainTextEdit()
        self.output.setPlaceholderText('生成后自动试读当前日志。也可以手动粘贴或修改 JSON。')
        layout.addWidget(self.output, 2)
        if self.patch:
            self.output.setPlaceholderText('保留上方代码。粘贴模型返回的变量映射，预览后手动复制，不会自动执行或修改源文件。')
            self.preview = QPlainTextEdit()
            self.preview.setReadOnly(True)
            self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.preview.hide()
            layout.addWidget(self.preview, 5)
        self.error = label('', 'muted')
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setMaximumHeight(82)
        layout.addWidget(self.error)
        self.test = button('预览补丁' if self.patch else '本地试读', 'chart')
        self.use = button('复制补丁' if self.patch else '填入实验设置', 'check', primary=True)
        cancel = button('取消', 'close')
        layout.addWidget(row(cancel, self.test, self.use))
        for b in self.findChildren(type(cancel)):
            b.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.output.textChanged.connect(self.invalidate)
        self.code.textChanged.connect(self._edited)
        self.copy.clicked.connect(self._copy)
        self.send.clicked.connect(self._send)
        self.test.clicked.connect(self._test)
        self.use.clicked.connect(self._use)
        cancel.clicked.connect(self.reject)
        self.invalidate()
        self.resize(620, min(640, self.screen().availableGeometry().height() - 70))

    def _edited(self):
        self.output.clear()
        self.invalidate()

    def invalidate(self):
        self.token = None
        self.use.setEnabled(False)
        self.error.clear()

    def _copy(self):
        try:
            QApplication.clipboard().setText(prompt(self.code.toPlainText(), patch=self.patch))
            self.error.setText('已复制提示词和代码。使用后请注意清理系统剪贴板历史。')
        except ValueError as exc:
            self.error.setText(str(exc))

    def _local(self):
        try:
            mapping = infer_mapping(self.code.toPlainText())
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.sdk.setChecked(True)
        self.output.setPlainText(mapping)
        self._test()

    def _busy(self, busy):
        for control in (self.code, self.output, self.send, self.test, self.copy, self.key):
            control.setEnabled(not busy)
        if self.patch:
            self.local.setEnabled(not busy)
            self.sdk.setEnabled(not busy)

    def _send(self):
        self.output.clear()
        self.invalidate()
        self.out = queue.Queue()
        key = self.key.text().strip() or os.getenv('DEEPSEEK_API_KEY', '').strip()
        self.key.clear()
        self._busy(True)
        self.error.setText('正在分析代码，请稍候…')
        threading.Thread(target=_request, args=(self.out, self.code.toPlainText(), key, self.patch), daemon=True).start()
        self.timer.start(150)

    def _poll(self):
        try:
            text, error = self.out.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self._busy(False)
        if error:
            self.error.setText(error)
            return
        self.output.setPlainText(text)
        self._test()

    def _show_patch(self):
        viewing = self.preview.isHidden()
        if viewing:
            snippet, note = recording_patch(self.output.toPlainText(), self.code.toPlainText(), sdk=self.sdk.isChecked())
            self.preview.setPlainText(snippet)
            self.error.setText('建议位置 · ' + note)
        self.use.setEnabled(viewing)
        self.preview.setVisible(viewing)
        for widget in (self.output, self.code, self.actions_row, self.local, self.sdk):
            widget.setVisible(not viewing)
        self.heading.setText('本地模板 · 请先核对变量、路径与缩进' if viewing else '变量映射')
        self.hint.setText('默认追加到训练工作目录的 xiaoxi.jsonl。运行训练后，在科研监控添加该文件。'
                          if viewing else '没有密钥？复制提示词到 DeepSeek 网页版，将返回的 JSON 粘贴到这里。')
        self.test.setText('返回编辑' if viewing else '预览补丁')
        self.test.setAccessibleName(self.test.text())

    def _test(self):
        self.invalidate()
        try:
            if self.patch:
                return self._show_patch()
            self.cfg, self.note = candidate(self.output.toPlainText())
            if self.editor.metric_field.currentText().strip() == self.cfg['metric']:
                self.cfg['split'] = self.editor.split.currentData()
        except ValueError as exc:
            self.error.setText(str(exc)[:160])
            return
        self.token = uuid.uuid4().hex
        self.error.setText('正在本地匹配近期日志…')
        self.editor.owner.dispatch('research.preview', dict(id=self.editor.job_id, token=self.token,
                                                           config=self.cfg), self.test)

    def receive(self, result):
        if not self.token or result.get('token') != self.token:
            return
        self.token = None
        if 'error' in result:
            self.error.setText(result['error'])
            return
        self.error.setText(result['summary'] + '\n' + self.note[:85])
        self.use.setEnabled(True)

    def _use(self):
        if self.patch:
            QApplication.clipboard().setText(self.preview.toPlainText())
            self.heading.setText('已复制补丁 · 请按注释分段放入主进程')
            return
        ed, cfg = self.editor, self.cfg
        changed = (ed.metric_field.currentText().strip(), ed.scale.currentData(), ed.unit.text().strip(),
                   ed.direction.currentData()) != tuple(cfg[k] for k in ('metric','scale','unit','direction'))
        ed.split.setCurrentIndex(ed.split.findData(cfg.get('split', 'auto')))
        if changed and (ed.target.text() or ed.baseline.text() or ed.comparable.isChecked()):
            ed.comparable.setChecked(False)
            ed.target.clear()
            ed.baseline.clear()
            ed.error.setText('指标口径变更，草稿已清空目标和基准。请重新核对后保存。')
        for field, key in ((ed.parser,'format'), (ed.direction,'direction'), (ed.scale,'scale')):
            field.setCurrentIndex(field.findData(cfg[key]))
        ed.metric_field.setCurrentText(cfg['metric'])
        ed.pattern.setText(cfg['pattern'])
        ed.unit.setText(cfg['unit'])
        ed.total.setText(str(cfg['total'] or ''))
        ed.tabs.button(0).click()
        self.accept()
