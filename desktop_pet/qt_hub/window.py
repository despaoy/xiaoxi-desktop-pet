"""Production Qt view: snapshots in, validated command requests out."""
import json
import re
from PySide6.QtCore import QPropertyAnimation, QEasingCurve, QSettings
from PySide6.QtWidgets import QGraphicsOpacityEffect, QSizeGrip
import time
import uuid
import weakref
from datetime import datetime
from PySide6.QtCore import QEvent, Qt, QTimer, QRectF, QPoint
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QShortcut, QKeySequence, QIcon
from PySide6.QtWidgets import (QApplication,QWidget,QHBoxLayout,QVBoxLayout,QScrollArea,
    QStackedWidget,QButtonGroup,QFrame,QLineEdit,QTextEdit,QPlainTextEdit,QComboBox,
    QSpinBox,QDoubleSpinBox,QAbstractSpinBox,QDialog,QDialogButtonBox,QListWidget,QListWidgetItem,
    QMessageBox,QSizePolicy,QAbstractItemView)
from shiboken6 import isValid
from .common import button,label,Card,Scene,duration,CardColumns,BASE
from .pages import HomePage,InteractionPage,UsagePage,SettingsPage
from .productivity import FocusPage,ShortcutsPage

PAGES=[('home','小屋首页','home'),('focus','专注与事项','clock'),('interaction','动作互动','heart'),
       ('shortcuts','快捷工具','tools'),('usage','时间回顾','chart'),('settings','设置','settings')]
STYLE='''
QWidget { color:@ink; font-size:14px; }
QWidget#cozyRoot, QStackedWidget, QScrollArea, QWidget#pageContent { background:transparent; }
QLabel { background:transparent; }
QFrame#selection { background:@selected; border-radius:13px; }
QPushButton[nav="true"]:hover:!checked { background:@soft; }
QComboBox QAbstractItemView, QMenu { background:@card; selection-background-color:@selected; }
QTableWidget::item { padding:3px; }
QTableCornerButton::section { background:@soft; border:none; }
QLabel[role="title"] { font-size:20px; font-weight:700; color:@ink; }
QLabel[role="heading"] { font-size:22px; font-weight:600; color:@ink; }
QLabel[role="cardTitle"] { font-size:17px; font-weight:600; }
QLabel[role="eyebrow"] { font-size:13px; color:@muted; }
QLabel[role="muted"] { font-size:12px; color:@muted; }
QLabel[role="timer"] { font-size:48px; font-weight:600; color:@ink; }
QLabel[role="hero"] { font-size:29px; font-weight:700; }
QLabel[role="speech"] { font-size:16px; }
QFrame#cozyCard { background:@card; border:1px solid @line; border-radius:17px; }
QPushButton { background:@soft; border:1px solid @line; border-radius:11px; padding:7px 12px; }
QPushButton:hover { background:@hover; border-color:@hover; }
QPushButton:pressed { background:@selected; }
QPushButton:focus { border:1px solid @accent; }
QPushButton:disabled { color:@disabled; background:@soft; border-color:@line; }
QPushButton[primary="true"] { color:white; background:@primary; border:1px solid @primary; font-weight:600; }
QPushButton[primary="true"]:hover { background:@active; }
QPushButton[primary="true"]:disabled { background:@disabled; border-color:@disabled; }
QPushButton[nav="true"] { text-align:left; padding:12px 10px; border:1px solid transparent; background:transparent; }
QPushButton[nav="true"][compact="true"] { text-align:center; padding:4px; }
QPushButton[nav="true"]:checked { background:transparent; color:@accent; font-weight:600; }
QLineEdit,QPlainTextEdit,QTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QDateTimeEdit { background:@field; border:1px solid @line; border-radius:8px; padding:7px; selection-background-color:@selected; min-height:20px; }
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus { border:2px solid @accent; }
QComboBox::drop-down { border:0; width:20px; }
QCheckBox { spacing:9px; padding:5px 1px; }
QCheckBox::indicator { width:18px; height:18px; border-radius:5px; border:1px solid @disabled; background:@card; }
QCheckBox::indicator:checked { background:@primary; border:2px solid @accent; }
QCheckBox:disabled { color:@disabled; }
QSlider::groove:horizontal { height:6px; background:@soft; border-radius:3px; }
QSlider::handle:horizontal { width:18px; margin:-6px 0; border:2px solid @primary; border-radius:9px; background:@card; }
QProgressBar { border:none; border-radius:5px; background:@soft; min-height:9px; }
QProgressBar::chunk { background:@accent; border-radius:5px; }
QScrollArea { border:none; }
QScrollBar:vertical { background:transparent; width:8px; margin:3px 0; }
QScrollBar::handle:vertical { background:@disabled; border-radius:4px; min-height:28px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background:transparent; }
QTableWidget,QListWidget { background:@card; border:1px solid @line; border-radius:10px; gridline-color:@line; }
QHeaderView::section { background:@soft; padding:7px; border:none; color:@muted; }
QTableWidget::item:selected,QListWidget::item:selected { background:@selected; color:@ink; }
QDialog { background:@base; }
QToolTip { background:@base; border:1px solid @line; padding:6px; color:@ink; }
'''


def theme_style(dark):
    colors = {
        'ink': ('#282641', '#efedff'), 'muted': ('#696681', '#b8b6d0'),
        'accent': ('#604bb6', '#d1c6ff'), 'card': ('#ffffff', '#24263a'),
        'line': ('#e6e4f2', '#393b52'), 'soft': ('#f2f0fd', '#34354e'),
        'selected': ('#e6e1ff', '#48416e'), 'hover': ('#e9e4ff', '#454362'),
        'disabled': ('#817f96', '#aaa8bf'), 'field': ('#fbfaff', '#1c1e30'),
        'base': ('#f6f6fc', '#191b2a'), 'primary': ('#604bb6', '#7155bc'),
        'active': ('#513d9f', '#8366cb')
    }
    return re.sub(r'@(\w+)', lambda match: colors[match[1]][int(dark)], STYLE)


class HubWindow(QWidget):
    def __init__(self,send_command,on_hide=None,preview=False,*,on_minimized=None):
        super().__init__();self.send_command=send_command;self.on_hide=on_hide;self.preview=preview
        self.on_minimized = on_minimized
        self.snapshot_failed = False
        self.snapshot={};self.pending={};self.pending_keys={};self.dialogs=[];self.drag_origin=None;self.last_editing=False;self.suspended_dialogs=[]
        self.setObjectName('cozyRoot');self.setWindowTitle('小汐的小屋');self.setWindowFlags(Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowMinimizeButtonHint)
        self.setWindowIcon(QIcon(str(BASE/'assets/ui/app-icon.ico')))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground);self.preferences = QSettings('XiaoXi', 'Hub')
        self.dark = self.preferences.value('dark', False, type=bool) if not preview else False
        self.setStyleSheet(theme_style(self.dark))
        self.setFont(QFont('Microsoft YaHei UI',10))
        screen=QApplication.primaryScreen().availableGeometry();self.resize(min(1120,screen.width()-24),min(790,screen.height()-24));self.setMinimumSize(min(680,screen.width()-24),min(460,screen.height()-24))
        self.move(screen.x()+(screen.width()-self.width())//2,screen.y()+(screen.height()-self.height())//2)
        outer=QVBoxLayout(self);outer.setContentsMargins(20,15,20,14);outer.setSpacing(10)
        head=QHBoxLayout();title=label('小汐的小屋','title');head.addWidget(title);head.addStretch()
        all_actions=button('全部操作','tools');all_actions.clicked.connect(self.show_actions);head.addWidget(all_actions)
        self.history_button=button('通知记录','bell');self.history_button.clicked.connect(self.show_history);head.addWidget(self.history_button)
        self.minimize_button=button('最小化','minimize');self.minimize_button.setToolTip('最小化到任务栏，点击任务栏图标恢复')
        self.minimize_button.clicked.connect(self.showMinimized);head.addWidget(self.minimize_button)
        close=button('收起','close');close.clicked.connect(self.close);head.addWidget(close);outer.addLayout(head)
        body=QHBoxLayout();body.setSpacing(18);nav=QWidget();self.sidebar=nav;nav.setFixedWidth(156);nl=QVBoxLayout(nav);nl.setContentsMargins(0,7,0,0);nl.setSpacing(7)
        self.nav_group=QButtonGroup(self);self.nav_buttons={};self.page_names=[x[0] for x in PAGES]
        for index,(key,text,ico) in enumerate(PAGES):
            b=button(text,ico);b.setProperty('nav',True);b.setCheckable(True);b.setMinimumHeight(48);self.nav_group.addButton(b,index);self.nav_buttons[key]=b;nl.addWidget(b)
        nl.addStretch()
        self.theme_button = button('浅色模式' if self.dark else '深色模式', 'spark')
        self.theme_button.clicked.connect(self.toggle_theme)
        nl.addWidget(self.theme_button)
        body.addWidget(nav)
        self.marker = QFrame(nav)
        self.marker.setObjectName('selection')
        self.marker.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.marker.lower()
        self.slide = QPropertyAnimation(self.marker, b'geometry', self)
        self.slide.setDuration(240)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.stack=QStackedWidget();self.page_widgets={};self.scrolls={}
        for key,cls in [('home',HomePage),('focus',FocusPage),('interaction',InteractionPage),('shortcuts',ShortcutsPage),('usage',UsagePage),('settings',SettingsPage)]:
            page=cls(self);page.setObjectName('pageContent');area=QScrollArea();area.setWidgetResizable(True);area.setWidget(page);area.setFrameShape(QFrame.Shape.NoFrame)
            self.page_widgets[key]=page;self.scrolls[key]=area;self.stack.addWidget(area)
        body.addWidget(self.stack,1);outer.addLayout(body,1)
        self.status=label('正在连接桌宠…','muted');self.status.setMinimumHeight(24)
        corner = QHBoxLayout()
        corner.addWidget(self.status, 1)
        corner.addWidget(QSizeGrip(self))
        outer.addLayout(corner)
        self.fade = QPropertyAnimation(self, b'windowOpacity', self)
        self.fade.setDuration(190)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.navigation_shortcuts=[]
        for index,page in enumerate(self.page_names,1):
            shortcut=QShortcut(QKeySequence(f'Ctrl+{index}'),self);shortcut.activated.connect(lambda key=page:self.select_page(key));self.navigation_shortcuts.append(shortcut)
        self.nav_group.idClicked.connect(lambda index:self.select_page(self.page_names[index]));self.select_page('home')
        app=QApplication.instance();app.focusChanged.connect(self.focus_changed)
        self.watchdog=QTimer(self);self.watchdog.timeout.connect(self.check_pending);self.watchdog.start(1000)
        self.stack.setEnabled(preview)

    def update_sidebar(self):
        compact = self.width() < 830
        self.sidebar.setFixedWidth(54 if compact else 156)
        for key, text, _ in PAGES:
            button = self.nav_buttons[key]
            button.setToolTip(text)
            button.setText('' if compact else text)
            if button.property('compact') != compact:
                button.setProperty('compact', compact)
                button.style().unpolish(button)
                button.style().polish(button)
        theme = '浅色模式' if self.dark else '深色模式'
        self.theme_button.setAccessibleName(theme)
        self.theme_button.setToolTip(theme)
        self.theme_button.setText('' if compact else theme)

    def resizeEvent(self,event):
        self.update_sidebar()
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.position_marker)
        # The scroll child's old minimum width must not prevent responsive stacking.
        available=max(0,event.size().width()-214)
        for columns in self.findChildren(CardColumns):
            columns.reflow(2 if available>=columns.breakpoint else 1)

    def select_page(self,page):
        aliases={'productivity':'focus','companion':'interaction','review':'usage'};page=aliases.get(page,page)
        if page not in self.page_widgets:return
        changed = self.stack.currentIndex() != self.page_names.index(page)
        self.stack.setCurrentIndex(self.page_names.index(page))
        self.nav_buttons[page].setChecked(True)
        self.position_marker(changed and self.isVisible())
        if changed and self.isVisible() and not self.preview:
            area = self.scrolls[page]
            effect = QGraphicsOpacityEffect(area)
            area.setGraphicsEffect(effect)
            transition = QPropertyAnimation(effect, b'opacity', effect)
            transition.setDuration(210)
            transition.setStartValue(.45)
            transition.setEndValue(1.)
            transition.setEasingCurve(QEasingCurve.Type.OutCubic)
            transition.finished.connect(lambda: QTimer.singleShot(0, effect, lambda: area.setGraphicsEffect(None)))
            transition.start()

    def position_marker(self, animate=False):
        target = self.nav_group.checkedButton()
        if target is None:
            return
        self.slide.stop()
        if animate:
            self.slide.setStartValue(self.marker.geometry())
            self.slide.setEndValue(target.geometry())
            self.slide.start()
        else:
            self.marker.setGeometry(target.geometry())

    def toggle_theme(self):
        self.dark = not self.dark
        self.update_sidebar()
        if not self.preview:
            self.preferences.setValue('dark', self.dark)
        self.setStyleSheet(theme_style(self.dark))
        self.update()
        QTimer.singleShot(0, self, self.position_marker)

    def keep_dialog(self,dialog):
        self.dialogs.append(dialog)
        dialog.finished.connect(lambda result,d=dialog:self._release_dialog(d))
    def _release_dialog(self,dialog):
        if dialog in self.dialogs:self.dialogs.remove(dialog)
        dialog.deleteLater()

    def is_pending(self,widget):
        return any(ref and ref() is widget for _,ref,_,_,_ in self.pending.values())

    def dispatch(self,action,payload=None,source_button=None,on_success=None):
        payload = dict(payload or {})
        if action.startswith('timer.') or (action == 'action.invoke' and payload.get('id') in ('productivity.focus', 'productivity.stop')):
            payload.setdefault('timer_revision', self.snapshot.get('timer_revision', 0))
        key=action+'\0'+json.dumps(payload,sort_keys=True,ensure_ascii=False)
        if action=='window.editing':key+='\0'+uuid.uuid4().hex
        if key in self.pending_keys:return self.pending_keys[key]
        if self.preview:
            self.toast('界面预览：未连接真实数据，不执行操作。');return None
        request_id=uuid.uuid4().hex
        ref=weakref.ref(source_button) if source_button is not None else None
        self.pending[request_id]=(key,ref,on_success,time.monotonic(),False);self.pending_keys[key]=request_id
        if source_button is not None:source_button.setEnabled(False)
        try:self.send_command({'id':request_id,'action':action,'payload':payload})
        except Exception as exc:
            self.apply_result({'id':request_id,'ok':False,'error':'发送失败：'+str(exc)})
        return request_id

    def apply_result(self,message):
        if message.get('id') == 'snapshot' and not message.get('ok'):
            self.snapshot_failed = True
            self.stack.setEnabled(False)
            self.toast(message.get('error') or '数据读取失败，正在重试。', True)
            return
        widget=None
        pending=self.pending.pop(message.get('id'),None)
        if pending:
            key,ref,callback,_,_=pending;self.pending_keys.pop(key,None);widget=ref() if ref else None
            if widget is not None and isValid(widget):widget.setEnabled(True)
        else:callback=None
        if message.get('snapshot'):
            self.apply_snapshot(message['snapshot'])
        if pending and key.startswith('window.editing' + '\0') and message.get('ok'):
            return
        if not message.get('ok',False):
            error=str(message.get('error') or '操作没有完成，请重试。');self.toast(error,True)
            if widget is not None and isValid(widget) and isinstance(widget.window(),QDialog):
                dialog=widget.window();notice=getattr(dialog,'error',None) or getattr(dialog,'command_error',None)
                if notice is None:
                    notice=label('');notice.setStyleSheet('color:#ae5f76;');dialog.layout().insertWidget(0,notice);dialog.command_error=notice
                notice.setText(error)
        else:
            result=message.get('result')
            if isinstance(result,str) and result:self.toast(result)
            elif pending and not pending[0].startswith('window.editing'):self.toast('已更新。')
            if callback:
                try:callback(result)
                except RuntimeError:pass  # The user may already have dismissed the form.
        # Reapply state-dependent disabled buttons after releasing request lock.
        for page in self.page_widgets.values():page.update_snapshot(self.snapshot)
        self._lock_pending()

    def apply_snapshot(self,snapshot):
        if not isinstance(snapshot,dict) or snapshot.get('version',1)!=1:
            self.toast('界面数据版本不匹配，请检查安装文件后重启。',True);return
        if self.snapshot_failed:
            self.snapshot_failed = False
            self.toast('数据读取已恢复。')
        self.snapshot=snapshot;self.stack.setEnabled(True)
        for page in self.page_widgets.values():page.update_snapshot(snapshot)
        self._lock_pending()
        if self.status.text()=='正在连接桌宠…':self.toast('小汐在这里，慢慢来。')

    def _lock_pending(self):
        for _,ref,_,_,_ in self.pending.values():
            widget=ref() if ref else None
            if widget is not None and isValid(widget):widget.setEnabled(False)

    # Aliases useful for simple view adapters and older development harnesses.
    update_snapshot=apply_snapshot
    def show_result(self,request_id,ok,result=None,error=''):
        self.apply_result({'id':request_id,'ok':ok,'result':result,'error':error})

    def toast(self,text,error=False):
        self.status.setText(('提示：' if error else '')+str(text));self.status.setStyleSheet('color:#ae5f76;' if error else '')

    def check_pending(self):
        now=time.monotonic()
        for request_id,(key,ref,cb,started,warned) in list(self.pending.items()):
            if now-started>12 and not warned:
                self.pending[request_id]=(key,ref,cb,started,True)
                self.toast('操作结果尚未确认，请勿重复提交。可先收起窗口，稍后查看。',True)

    def focus_changed(self,old,new):
        editable=isinstance(new,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox)) or (isinstance(new,QComboBox) and new.isEditable())
        # Dialogs also belong to this view; no text content leaves the widget here.
        if editable!=self.last_editing:
            self.last_editing=editable
            if not self.preview:self.dispatch('window.editing',{'editing':editable})

    @staticmethod
    def timer_remaining(snapshot):
        timer=snapshot.get('timer')
        if not timer:return 0
        if timer.get('paused'):return max(0,float(timer.get('remaining',0)))
        if 'remaining_seconds' in timer:return max(0,float(timer['remaining_seconds']))
        try:return max(0,(datetime.fromisoformat(timer['due'])-datetime.fromisoformat(snapshot.get('now') or datetime.now().isoformat())).total_seconds())
        except (ValueError,KeyError,TypeError):return 0

    def edit_favorites(self):
        d=QDialog(self);d.setWindowTitle('编辑常用操作');d.resize(500,430);l=QVBoxLayout(d);l.addWidget(label('最多选择四项；拖动调整顺序，主页和收藏快捷键同步使用。','muted'))
        box=QListWidget();l.addWidget(box)
        box.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        selected=self.snapshot.get('favorites',[])
        actions=self.snapshot.get('actions',[])
        actions=sorted(actions,key=lambda a:selected.index(a['id']) if a['id'] in selected else len(selected))
        for a in actions:
            item=QListWidgetItem(a['title']);item.setData(Qt.ItemDataRole.UserRole,a['id']);item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(Qt.CheckState.Checked if a['id'] in self.snapshot.get('favorites',[]) else Qt.CheckState.Unchecked);box.addItem(item)
        count=label('','muted');l.addWidget(count)
        def selected_count(*_):
            total=sum(box.item(i).checkState()==Qt.CheckState.Checked for i in range(box.count()))
            count.setText(f'已选 {total} / 4'+('，请取消多选的项目' if total>4 else ''))
        box.itemChanged.connect(selected_count);selected_count()
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);l.addWidget(buttons);buttons.rejected.connect(d.reject)
        def save():
            ids=[box.item(i).data(Qt.ItemDataRole.UserRole) for i in range(box.count()) if box.item(i).checkState()==Qt.CheckState.Checked]
            if len(ids)>4:QMessageBox.information(d,'常用操作','最多选择四项。');return
            self.dispatch('settings.favorites',{'ids':ids},buttons.button(QDialogButtonBox.StandardButton.Save),lambda result:d.accept())
        buttons.accepted.connect(save);self.keep_dialog(d);d.open()

    def show_actions(self):
        d=QDialog(self);d.setWindowTitle('全部已注册操作');d.resize(520,520);layout=QVBoxLayout(d)
        layout.addWidget(label('包含插件扩展操作；不可用的操作会显示为灰色。','muted'))
        scroll=QScrollArea();scroll.setWidgetResizable(True);content=QWidget();items=QVBoxLayout(content);scroll.setWidget(content);layout.addWidget(scroll)
        for action in self.snapshot.get('actions',[]):
            b=button(action['title'],'spark');b.setEnabled(action.get('enabled',True));b.clicked.connect(lambda checked=False,a=action['id'],w=b:self.dispatch('action.invoke',{'id':a},w));items.addWidget(b)
        items.addStretch();self.keep_dialog(d);d.open()

    def hideEvent(self,event):
        # Owned editors are top-level Qt windows: hide them too, but retain drafts.
        self.suspended_dialogs=[d for d in self.findChildren(QDialog) if isValid(d) and d.isVisible()]
        for dialog in self.suspended_dialogs:dialog.hide()
        if self.last_editing:self.focus_changed(None,None)
        super().hideEvent(event)

    def showEvent(self,event):
        super().showEvent(event)
        self.update_sidebar()
        self.position_marker()
        if not self.preview:
            self.fade.setStartValue(.76)
            self.fade.setEndValue(1.)
            self.fade.start()
        for dialog in self.suspended_dialogs:
            if isValid(dialog):dialog.show()
        self.suspended_dialogs=[]

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and getattr(self, 'on_minimized', None):
            was_minimized = bool(event.oldState() & Qt.WindowState.WindowMinimized)
            if was_minimized != self.isMinimized():
                self.on_minimized(self.isMinimized())

    def restore(self):
        # Clear just WindowMinimized, preserving the user's maximized layout.
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def show_history(self):
        d=QDialog(self);d.setWindowTitle('通知记录');d.resize(580,480);l=QVBoxLayout(d);l.addWidget(label('免打扰期间的提醒也会保留在这里。','muted'));history=QListWidget();l.addWidget(history)
        for event in reversed(self.snapshot.get('history',[])):
            history.addItem(str(event.get('at',''))+'  '+str(event.get('title',''))+'\n'+str(event.get('body','')))
        if not history.count():history.addItem('暂无通知。')
        close=button('关闭','close');close.clicked.connect(d.accept);l.addWidget(close);self.keep_dialog(d);d.open()

    def confirm_exit(self):
        answer=QMessageBox.question(self,'退出桌宠','退出后计时和提醒将停止运行。确定退出吗？',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer==QMessageBox.StandardButton.Yes:self.dispatch('app.exit',{})

    def closeEvent(self,event):
        if self.last_editing and not self.preview:self.dispatch('window.editing',{'editing':False})
        self.last_editing=False
        if not self.preview:self.dispatch('window.close',{})
        if self.on_hide:self.on_hide()
        event.ignore();self.hide()
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:self.close()
        else:super().keyPressEvent(event)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and event.position().y()<64:self.drag_origin=event.globalPosition().toPoint()-self.frameGeometry().topLeft()
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.drag_origin is not None and event.buttons()&Qt.MouseButton.LeftButton:self.move(event.globalPosition().toPoint()-self.drag_origin)
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):self.drag_origin=None;super().mouseReleaseEvent(event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i in range(8,0,-1):
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(91,66,112,max(1,12-i)))
            p.drawRoundedRect(QRectF(8-i/2,8-i/2,self.width()-16+i,self.height()-16+i),24,24)
        p.setPen(QColor('#393b52' if self.dark else '#e3dff3'));p.setBrush(QColor('#191b2a' if self.dark else '#f6f6fc'));p.drawRoundedRect(QRectF(8,8,self.width()-16,self.height()-16),22,22);p.end()
