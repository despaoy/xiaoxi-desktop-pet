"""Production Qt view: snapshots in, validated command requests out."""
import json
import re
import time
import uuid
import weakref

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QLinearGradient, QColor, QFont, QPainter, QPainterPath, QPen, QShortcut, QKeySequence, QIcon
from PySide6.QtWidgets import (QApplication,QWidget,QHBoxLayout,QVBoxLayout,QScrollArea,
    QStackedWidget,QButtonGroup,QFrame,QLineEdit,QTextEdit,QPlainTextEdit,QComboBox,
    QAbstractSpinBox,QDialog,QDialogButtonBox,QListWidget,QListWidgetItem,
    QMessageBox,QAbstractItemView,QGraphicsOpacityEffect,QSizeGrip)
from shiboken6 import isValid
from .common import aurora,button,label,CardColumns,BASE,_button_icon
from .pages import HomePage,InteractionPage,UsagePage,SettingsPage
from .productivity import FocusPage,ShortcutsPage
from .workbench import WorkbenchPage

PAGES=[('home','小屋首页','home'),('focus','专注与事项','clock'),('interaction','动作互动','heart'),
       ('shortcuts','快捷工具','tools'),('usage','时间回顾','chart'),('settings','设置','settings'),('workbench','工作台','grid')]
LAB_TITLES = {'home': '科研概览', 'workbench': '实验与工具'}
STYLE='''
QWidget { color:@ink; font-size:14px; }
QWidget#cozyRoot, QStackedWidget, QScrollArea, QWidget#pageContent, QWidget#labContent { background:transparent; }
QLabel { background:transparent; }
QPushButton#clockFace { background:transparent; border:0; color:@ink; font:600 37px "Segoe UI"; padding:0; }
QPushButton#clockFace:hover, QPushButton#clockFace:focus { color:@accent; }
QPushButton[timerTab="true"] { padding:4px 6px; background:transparent; color:@muted; border:none; border-bottom:2px solid transparent; border-radius:0; font-size:13px; }
QPushButton[timerTab="true"]:hover { color:@accent; background:transparent; }
QPushButton[timerTab="true"]:focus { border-bottom:2px solid @line; }
QPushButton[timerTab="true"]:checked { color:@accent; font-weight:600; border-bottom:2px solid @grad1; background:transparent; }
QPushButton[stepper="true"] { border:0; background:@soft; color:@accent; font-weight:600; border-radius:18px; padding:0; }
QPushButton[stepper="true"]:hover { background:@selected; }
QPushButton[stepper="true"]:disabled { color:@disabled; }
QPushButton[stepper="true"]:focus { border:1px solid @accent; }
QFrame#selection { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(139,123,255,70), stop:0.55 rgba(255,158,199,0)); border:none; border-left:3px solid @grad1; border-radius:0; }
QPushButton[chrome="true"] { background:transparent; border:1px solid transparent; color:@muted; padding:5px 8px; }
QPushButton[chrome="true"]:hover { background:@selected; color:@accent; }
QPushButton[chrome="true"]:focus { border-color:@accent; }
QPushButton[metric="true"] { background:@glass; color:@accent; padding:8px 2px; font-size:13px; font-weight:600; border-radius:14px; }
QPushButton[metric="true"]:hover { background:@selected; border-color:@accent; }
QFrame#studioBar { background:@strip; border:1px solid @edge; border-radius:16px; }
QPushButton[studio="true"] { border-radius:12px; padding:6px; background:transparent; color:@muted; border-color:transparent; }
QPushButton[studio="true"]:hover { background:@hover; }
QPushButton[studio="true"]:checked { background:@card; color:@accent; border-color:transparent; font-weight:600; }
QPushButton[nav="true"]:hover:!checked { background:transparent; color:@accent; }
QPushButton[nav="true"]:focus { border:1px solid @accent; }
QWidget#labContent QPushButton[primary="true"] { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @blue1, stop:1 @blue2); border:none; border-radius:14px; }
QWidget#labContent QPushButton[primary="true"]:hover { background:@blueHover; border:none; }
QWidget#labContent QPushButton[primary="true"]:disabled { background:@disabled; border:none; }
QWidget#labContent QLabel[role="eyebrow"], QWidget#labContent QPushButton[stepper="true"],
QPushButton#researchMode:checked, QWidget#labNav QPushButton:checked { color:@blueText; }
QWidget#labContent QPushButton[timerTab="true"]:checked { background:transparent; color:@blueText; border-bottom:2px solid @blueText; }
QWidget#labContent QSlider::handle:horizontal { border-color:@blueText; }
QWidget#labContent QCheckBox::indicator:checked { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @blue1, stop:1 @blue2); border:none; }
QWidget#labContent QSlider::sub-page:horizontal, QWidget#labContent QProgressBar::chunk { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @blue1, stop:1 @blue2); }
QPushButton#researchMode:checked { background:@blueTint; }
QWidget#labNav QFrame#selection { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(79,123,255,65), stop:0.55 rgba(127,178,255,0)); border:none; border-left:3px solid @blue1; border-radius:0; }
QFrame#divider { background:@line; }
QDialog QListWidget::item { padding:8px; }
QComboBox QAbstractItemView, QMenu { background:@card; selection-background-color:@selected; }
QTableWidget::item { padding:3px; }
QTableCornerButton::section { background:@soft; border:none; }
QLabel[role="title"] { font-size:17px; font-weight:600; color:@ink; }
QLabel[role="heading"] { font-size:22px; font-weight:600; color:@ink; }
QLabel[role="error"] { font-size:12px; color:@danger; }
QLabel[role="cardTitle"] { font-size:16px; font-weight:600; }
QLabel[role="eyebrow"] { font-size:13px; color:@accent; font-weight:600; }
QLabel[role="muted"] { font-size:12px; color:@muted; }
QLabel[role="timer"] { font-size:48px; font-weight:600; color:@ink; }
QLabel[role="hero"] { font-size:32px; font-weight:700; }
QLabel[role="speech"] { font-size:16px; }
QFrame#cozyCard { background:transparent; border:none; }
QPushButton { background:transparent; border:1px solid transparent; border-radius:12px; padding:7px 11px; color:@accent; font-weight:500; }
QPushButton:hover { background:@ghostHover; border-color:transparent; color:@accent; }
QPushButton:pressed { background:@ghostPress; color:@accent; }
QPushButton:focus { border:1px solid @accent; background:@hover; }
QPushButton:disabled { color:@disabled; background:transparent; border-color:transparent; }
QDialog QPushButton { background:@soft; color:@ink; }
QDialog QPushButton:hover { background:@hover; }
QPushButton[primary="true"] { color:white; border:none; font-weight:600; background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @grad1, stop:1 @grad2); border-radius:14px; }
QPushButton[primary="true"]:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @grad1h, stop:1 @grad2h); border:none; }
QPushButton[primary="true"]:disabled { background:@disabled; border:none; }
QPushButton[nav="true"] { text-align:left; padding:12px 10px; border:1px solid transparent; background:transparent; color:@ink; }
QPushButton[nav="true"][compact="true"] { text-align:center; padding:4px; }
QPushButton[nav="true"]:checked { background:transparent; color:@accent; font-weight:600; }
QLineEdit,QPlainTextEdit,QTextEdit,QComboBox,QSpinBox,QDoubleSpinBox,QDateTimeEdit { background:@field; border:1px solid @line; border-radius:12px; padding:7px 9px; selection-background-color:@selected; min-height:20px; }
QLineEdit#commandInput { background:transparent; border:none; border-bottom:1px solid @line; border-radius:0; padding:7px 2px; }
QLineEdit#commandInput:focus { border-bottom:2px solid @accent; }
QDateTimeEdit QLineEdit, QSpinBox QLineEdit { border:0; padding:0; min-height:0; background:transparent; }
QTimeEdit { min-height:26px; font-weight:600; color:@accent; }
QTimeEdit::up-button, QTimeEdit::down-button { width:22px; }
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus,QTimeEdit:focus { border:1px solid @accent; }
QSpinBox#clockInput { font-size:26px; color:@accent; font-weight:600; padding:0; background:transparent; border:none; border-bottom:2px solid @accent; border-radius:0; }
QSpinBox#clockInput:focus { border:none; border-bottom:2px solid @accent; }
QComboBox::drop-down { border:0; width:26px; }
QComboBox::down-arrow { image:url("UI_ROOT/expand.svg"); width:14px; height:14px; }
QComboBox { padding-right:25px; }
QCheckBox { spacing:9px; padding:5px 1px; }
QCheckBox::indicator { width:18px; height:18px; border-radius:6px; border:1px solid @disabled; background:@card; }
QCheckBox::indicator:checked { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @grad1, stop:1 @grad2); border:none; image:url("UI_ROOT/check.svg"); }
QCheckBox:disabled { color:@disabled; }
QSlider::groove:horizontal { height:8px; background:@soft; border-radius:4px; }
QSlider::sub-page:horizontal { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @grad1, stop:1 @grad2); border-radius:4px; }
QSlider::handle:horizontal { width:18px; margin:-5px 0; border:2px solid @grad1; border-radius:9px; background:@card; }
QProgressBar { border:none; border-radius:6px; background:@soft; min-height:9px; }
QProgressBar::chunk { background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @grad1, stop:1 @grad2); border-radius:6px; }
QScrollArea { border:none; }
QScrollBar:vertical { background:transparent; width:8px; margin:3px 0; }
QScrollBar::handle:vertical { background:@line; border-radius:4px; min-height:28px; }
QScrollBar::handle:vertical:hover { background:@disabled; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background:transparent; }
QTableWidget,QListWidget { background:@glass; border:1px solid @edge; border-radius:14px; gridline-color:@line; }
QHeaderView::section { background:@soft; padding:7px; border:none; color:@muted; }
QTableWidget::item:selected,QListWidget::item:selected { background:@selected; color:@ink; }
QDialog { background:@base; }
QToolTip { background:@base; border:1px solid @line; padding:6px; color:@ink; }
'''


def theme_style(dark):
    from desktop_pet.theme import DARK, LIGHT
    colors = (DARK if dark else LIGHT)._asdict()
    colors.update({
        'glass': 'rgba(40,44,70,175)' if dark else 'rgba(255,255,255,165)',
        'edge': 'rgba(255,255,255,28)' if dark else 'rgba(255,255,255,215)',
        'soft': 'rgba(255,255,255,14)' if dark else 'rgba(110,92,210,16)',
        'hover': 'rgba(193,181,255,34)' if dark else 'rgba(139,123,255,30)',
        'ghostHover': 'rgba(193,181,255,56)' if dark else 'rgba(139,123,255,52)',
        'ghostPress': 'rgba(193,181,255,76)' if dark else 'rgba(139,123,255,72)',
        'selected': 'rgba(160,140,255,52)' if dark else 'rgba(139,123,255,42)',
        'line': 'rgba(255,255,255,30)' if dark else 'rgba(110,100,180,40)',
        'field': 'rgba(18,21,38,165)' if dark else 'rgba(255,255,255,190)',
        'strip': 'rgba(255,255,255,12)' if dark else 'rgba(255,255,255,110)',
        'grad1': '#7a68f0' if dark else '#8b7bff',
        'grad2': '#e98bb8' if dark else '#ff9ec7',
        'grad1h': '#8a7af5' if dark else '#9a8cff',
        'grad2h': '#f29cc4' if dark else '#ffb0d3',
        'blue1': '#4766d5' if dark else '#4f7bff',
        'blue2': '#6f95f0' if dark else '#7fb2ff',
        'muted': '#bdc3dc' if dark else '#59647e',
        'blueHover': '#5474df' if dark else '#2e4fb7',
        'blueText': '#b1c9ff' if dark else '#2b4ebc',
        'blueTint': '#283960' if dark else '#e3ebff',
        'base': '#16192a' if dark else '#f5f7fd',
    })
    return re.sub(r'@(\w+)', lambda match: colors[match[1]], STYLE).replace('UI_ROOT', (BASE/'assets/ui').as_posix())


class HubWindow(QWidget):
    palette_changed = Signal(bool, bool)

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
        head = QHBoxLayout()
        head.setSpacing(6)
        identity = QWidget()
        identity_row = QHBoxLayout(identity)
        identity_row.setContentsMargins(0, 0, 0, 0)
        identity_row.setSpacing(8)
        self.identity = identity
        avatar = label()
        avatar.setPixmap(self.windowIcon().pixmap(32, 32))
        identity_row.addWidget(avatar)
        self.brand = label('小汐的小屋', 'title', False)
        identity_row.addWidget(self.brand)
        identity_row.addStretch()
        head.addWidget(identity)
        self.mode = self.current_tool_mode = 'daily'
        self.last_pages = {'daily': 'home', 'research': 'lab'}
        self.last_tools = {'daily': 'presence', 'research': 'research'}
        self.modes = QButtonGroup(self)
        switch = QFrame()
        switch.setObjectName('studioBar')
        buttons = QHBoxLayout(switch)
        buttons.setContentsMargins(4, 3, 4, 3)
        buttons.setSpacing(2)
        for index, (name, icon) in enumerate((('日常', 'home'), ('科研', 'lab'))):
            option = button(name, icon)
            option.setProperty('studio', True)
            option.setFixedSize(84, 34)
            if index == 1:
                option.setObjectName('researchMode')
            option.setCheckable(True)
            option.setToolTip('切换到' + name + '  Ctrl+Tab')
            self.modes.addButton(option, index)
            buttons.addWidget(option)
        self.modes.button(0).setChecked(True)
        self.modes.idClicked.connect(lambda i: self.switch_mode('research' if i else 'daily'))
        QShortcut(QKeySequence('Ctrl+Tab'), self).activated.connect(
            lambda: self.switch_mode('daily' if self.mode == 'research' else 'research'))
        head.addWidget(switch)
        head.addStretch()
        all_actions = button('查找操作', 'search')
        all_actions.setToolTip('查找操作  Ctrl+K')
        all_actions.clicked.connect(self.show_actions)
        head.addWidget(all_actions)
        self.find_action = QShortcut(QKeySequence('Ctrl+K'), self)
        self.find_action.activated.connect(self.show_actions)
        self.history_button=button('通知记录','bell');self.history_button.clicked.connect(self.show_history);head.addWidget(self.history_button)
        self.history_button.setToolTip('通知记录')
        divider = QFrame()
        divider.setObjectName('divider')
        divider.setFixedSize(1, 20)
        head.addWidget(divider)
        self.minimize_button=button('最小化','minimize');self.minimize_button.setToolTip('最小化到任务栏，点击任务栏图标恢复')
        self.minimize_button.clicked.connect(self.showMinimized);head.addWidget(self.minimize_button)
        close=button('收起','close');close.clicked.connect(self.close);head.addWidget(close);outer.addLayout(head)
        for control in (all_actions, self.history_button, self.minimize_button, close):
            control.setProperty('chrome', True)
            control.setFixedWidth(38)
            control.setText('')
        close.setToolTip('收起小屋')
        body=QHBoxLayout();body.setSpacing(24);nav=QWidget();self.sidebar=nav;nav.setFixedWidth(156);nl=QVBoxLayout(nav);nl.setContentsMargins(0,7,0,0);nl.setSpacing(7)
        self.nav_group=QButtonGroup(self);self.nav_buttons={};self.page_names=[x[0] for x in PAGES]
        for index,(key,text,ico) in enumerate(PAGES):
            b=button(text,ico);b.setProperty('nav',True);b.setCheckable(True);b.setMinimumHeight(48);self.nav_group.addButton(b,index);self.nav_buttons[key]=b;nl.addWidget(b)
        nl.addStretch()
        self.theme_button = button('浅色模式' if self.dark else '深色模式', 'moon')
        self.theme_button.setProperty('chrome', True)
        self.theme_button.clicked.connect(self.toggle_theme)
        nl.addWidget(self.theme_button)
        body.addWidget(nav)
        self.marker = QFrame(nav)
        self.marker.setObjectName('selection')
        self.marker.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.marker.lower()
        self.slide = QPropertyAnimation(self.marker, b'geometry', self)
        self.slide.setDuration(180)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.stack=QStackedWidget();self.page_widgets={};self.scrolls={}
        for key,cls in [('home',HomePage),('focus',FocusPage),('interaction',InteractionPage),('shortcuts',ShortcutsPage),('usage',UsagePage),('settings',SettingsPage),('workbench',WorkbenchPage)]:
            self._add_page(key, cls(self))
        body.addWidget(self.stack,1);outer.addLayout(body,1)
        self.status=label('正在连接桌宠…','muted');self.status.setMinimumHeight(24)
        corner = QHBoxLayout()
        self.status.setContentsMargins(180, 0, 0, 0)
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
        self.watchdog=QTimer(self);self.watchdog.timeout.connect(self.check_pending);self.watchdog.setInterval(1000)
        self.stack.setEnabled(preview)

    def _add_page(self, key, page):
        page.setObjectName('labContent' if key == 'lab' else 'pageContent')
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setViewportMargins(0, 0, 5, 0)
        area.setWidget(page)
        area.setFrameShape(QFrame.Shape.NoFrame)
        self.page_widgets[key]=page;self.scrolls[key]=area;self.stack.addWidget(area)

    def switch_mode(self, mode):
        if self.mode == mode:
            return
        bench = self.page_widgets['workbench']
        if self.current_tool_mode == self.mode:
            self.last_tools[self.mode] = bench.key
        self.mode = mode
        research = mode == 'research'
        if research and 'lab' not in self.page_widgets:
            from .lab import LabPage
            self._add_page('lab', LabPage(self))
        selected = self.modes.button(int(research))
        selected.setChecked(True)
        if self.focusWidget() in self.modes.buttons():
            selected.setFocus()
        self.brand.setText('小汐研究室' if research else '小汐的小屋')
        self.sidebar.setObjectName('labNav' if research else 'dailyNav')
        for widget in (self.marker, *self.nav_buttons.values()):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self.update()
        for key in ('interaction', 'usage'):
            self.nav_buttons[key].setVisible(not research)
        self.sidebar.layout().insertWidget(1 if research else 6, self.nav_buttons['workbench'])
        self.update_sidebar()
        self.sidebar.layout().activate()
        self.select_page(self.last_pages[mode])
        self.palette_changed.emit(self.dark, self.mode == 'research')
        QTimer.singleShot(0, self, self.position_marker)

    def update_sidebar(self):
        compact = self.width() < 830
        self.sidebar.setFixedWidth(54 if compact else 156)
        self.identity.setFixedWidth(self.sidebar.width() + 18)
        self.brand.setVisible(not compact)
        tint = '#b6bdd9' if self.dark else '#616d91'
        self.status.setContentsMargins(78 if compact else 180, 0, 0, 0)
        for key, text, icon in PAGES:
            if self.mode == 'research':
                text = LAB_TITLES.get(key, text)
            button = self.nav_buttons[key]
            if key == 'home' and self.mode == 'research':
                icon = 'lab'
            button.setIcon(_button_icon(icon, tint))
            button.setAccessibleName(text)
            button.setMinimumHeight(36 if self.height() < 590 else 48)
            button.setToolTip(text)
            button.setText('' if compact else '  ' + text)
            if button.property('compact') != compact:
                button.setProperty('compact', compact)
                button.style().unpolish(button)
                button.style().polish(button)
        theme = '浅色模式' if self.dark else '深色模式'
        self.theme_button.setIcon(_button_icon('sun' if self.dark else 'moon', tint))
        self.theme_button.setAccessibleName(theme)
        self.theme_button.setToolTip(theme)
        self.theme_button.setText('' if compact else theme)

    def resizeEvent(self,event):
        size, old = event.size(), event.oldSize()
        if (not old.isValid() or (size.width() < 830) != (old.width() < 830)
                or (size.height() < 590) != (old.height() < 590)):
            self.update_sidebar()
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.position_marker)
        self.page_widgets['home'].scene.setVisible(event.size().height() >= 555)
        # The scroll child's old minimum width must not prevent responsive stacking.
        available=max(0,event.size().width()-214)
        for columns in self.findChildren(CardColumns):
            columns.reflow(2 if available>=columns.breakpoint else 1)

    def select_page(self, page, *, tool=None):
        aliases={'productivity':'focus','companion':'interaction','review':'usage'};page=aliases.get(page,page)
        if self.mode == 'research':
            if page in ('interaction', 'usage'):
                self.switch_mode('daily')
            elif page == 'home':
                page = 'lab'
        if page not in self.page_widgets:
            return
        bench = self.page_widgets['workbench']
        changed = self.stack.currentWidget() != self.scrolls[page]
        self.last_pages[self.mode] = page
        # Open the requested tool directly so the previous panel is never built in passing.
        if page == 'workbench' and (tool or self.current_tool_mode != self.mode):
            self.current_tool_mode = self.mode
            bench.update_snapshot(self.snapshot, tool or self.last_tools[self.mode])
            self._lock_pending()
        elif changed and self.snapshot:
            self.page_widgets[page].update_snapshot(self.snapshot)
            self._lock_pending()
        if changed and self.stack.currentWidget().graphicsEffect():
            self.stack.currentWidget().setGraphicsEffect(None)
        self.stack.setCurrentWidget(self.scrolls[page])
        self.nav_buttons['home' if page == 'lab' else page].setChecked(True)
        self.position_marker(changed and self.isVisible())
        if changed and self.isVisible() and not self.preview:
            area = self.scrolls[page]
            effect = QGraphicsOpacityEffect(area)
            area.setGraphicsEffect(effect)
            transition = QPropertyAnimation(effect, b'opacity', effect)
            transition.setDuration(170)
            transition.setStartValue(.72)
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
            start, end = self.marker.geometry(), target.geometry()
            # Long jumps must not highlight unrelated rows on the way.
            if abs(start.y() - end.y()) > end.height() * 1.5:
                start = end.adjusted(8, 2, -8, -2)
            self.slide.setStartValue(start)
            self.slide.setEndValue(end)
            self.slide.start()
        else:
            self.marker.setGeometry(target.geometry())

    def toggle_theme(self):
        self.dark = not self.dark
        self.update_sidebar()
        if not self.preview:
            self.preferences.setValue('dark', self.dark)
        self.setStyleSheet(theme_style(self.dark))
        self.palette_changed.emit(self.dark, self.mode == 'research')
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
        if not self.watchdog.isActive():
            self.watchdog.start()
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
        if not self.pending:
            self.watchdog.stop()
        if pending:
            key,ref,callback,_,_=pending;self.pending_keys.pop(key,None);widget=ref() if ref else None
            if widget is not None and isValid(widget):widget.setEnabled(True)
        else:callback=None
        if pending and key.startswith('window.editing' + '\0') and message.get('ok'):
            return
        if 'snapshot' in message:
            self.apply_snapshot(message['snapshot'])
        elif not message.get('ok') and self.snapshot:
            # Only a failed command should restore old checkbox values.
            self._render_current()
        if not message.get('ok',False):
            error=str(message.get('error') or '操作没有完成，请重试。');self.toast(error,True)
            if widget is not None and isValid(widget) and isinstance(widget.window(),QDialog):
                dialog=widget.window();notice=getattr(dialog,'error',None) or getattr(dialog,'command_error',None)
                if notice is None:
                    notice=label('');notice.setStyleSheet('color:#ae5f76;');dialog.layout().insertWidget(0,notice);dialog.command_error=notice
                notice.setText(error)
        else:
            result=message.get('result')
            if not self.snapshot_failed:
                if isinstance(result, str) and result:
                    self.toast(result)
                elif pending and not key.startswith('research.preview'):
                    self.toast('已更新。')
            if callback:
                try:callback(result)
                except RuntimeError:pass  # The user may already have dismissed the form.

    def _render_current(self):
        page = self.last_pages[self.mode]
        self.page_widgets[page].update_snapshot(self.snapshot)
        # A research editor may remain open during programmatic navigation.
        bench = self.page_widgets['workbench']
        panel = bench.panels['research']
        if panel is not None and panel._editors and (page != 'workbench' or bench.key != 'research'):
            panel.update_snapshot(self.snapshot)
        self._lock_pending()

    def apply_snapshot(self,snapshot):
        if not isinstance(snapshot,dict) or snapshot.get('version',1)!=1:
            self.toast('界面数据版本不匹配，请检查安装文件后重启。',True);return
        if self.snapshot_failed:
            self.snapshot_failed = False
            self.toast('数据读取已恢复。')
        previous, self.snapshot = self.snapshot, snapshot
        self.stack.setEnabled(True)
        # Hidden countdowns only need revision changes.
        if any(previous.get(k) != snapshot.get(k) for k in ('timer_revision', 'timer_options')):
            for key in ('home', 'focus', 'lab'):
                if key not in self.scrolls:
                    continue
                if self.stack.currentWidget() != self.scrolls[key]:
                    self.page_widgets[key].countdown.update_snapshot(snapshot)
        self._render_current()
        if self.status.text()=='正在连接桌宠…':self.toast('小汐已连接')

    def _lock_pending(self):
        for _,ref,_,_,_ in self.pending.values():
            widget=ref() if ref else None
            if widget is not None and isValid(widget):widget.setEnabled(False)

    def toast(self,text,error=False):
        self.status.setText(('提示：' if error else '') + str(text))
        role = 'error' if error else 'muted'
        if self.status.property('role') != role:
            self.status.setProperty('role', role)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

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
        dialog = QDialog(self)
        dialog.setWindowTitle('查找操作')
        dialog.resize(476, 490)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText('搜索操作或页面…')
        search.setClearButtonEnabled(True)
        layout.addWidget(search)
        results = QListWidget()
        layout.addWidget(results)
        note = label('输入关键词筛选，按回车打开，Esc 退出。', 'muted')
        layout.addWidget(note)
        revision = self.snapshot.get('timer_revision', 0)
        titles = LAB_TITLES if self.mode == 'research' else {}
        choices = [(titles.get(key, title), key, True, True) for key, title, _ in PAGES]
        choices.extend((a['title'], a['id'], False, a.get('enabled', True))
                       for a in self.snapshot.get('actions', []))
        def populate(text):
            results.clear()
            term = text.casefold().strip()
            for title, key, page, enabled in choices:
                if term not in title.casefold() and term not in key.casefold():
                    continue
                item = QListWidgetItem(('页面    ' if page else '操作    ') + title)
                item.setData(Qt.ItemDataRole.UserRole, (key, page))
                if not enabled:
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                results.addItem(item)
                if enabled and results.currentRow() == -1:
                    results.setCurrentItem(item)
            note.setText('输入关键词筛选，按回车打开，Esc 退出。' if results.count() else '没有匹配的操作')
        def invoke(item):
            if not dialog.isVisible() or not results.isEnabled() or not item or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
                return
            key, page = item.data(Qt.ItemDataRole.UserRole)
            if page:
                dialog.accept()
                self.select_page(key)
            else:
                payload = {'id':key}
                if key in ('productivity.focus', 'productivity.stop'):
                    payload['timer_revision'] = revision
                self.dispatch('action.invoke', payload, results, lambda _:dialog.accept())
        next_item = QShortcut(QKeySequence('Down'), search)
        next_item.setContext(Qt.ShortcutContext.WidgetShortcut)
        next_item.activated.connect(results.setFocus)
        search.textChanged.connect(populate)
        search.returnPressed.connect(lambda: invoke(results.currentItem()) if results.isEnabled() else None)
        results.itemClicked.connect(invoke)
        results.itemActivated.connect(invoke)
        populate('')
        self.keep_dialog(dialog)
        dialog.open()
        search.setFocus()

    def hideEvent(self,event):
        self._aurora = self._aurora_key = self._alternate = None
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
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(120,96,200,max(1,12-i)))
            p.drawRoundedRect(QRectF(8-i/2,8-i/2,self.width()-16+i,self.height()-16+i),24,24)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(8,8,self.width()-16,self.height()-16),22,22)
        p.setClipPath(frame)
        w = max(1, self.width() - 16)
        h = max(1, self.height() - 16)
        key = (w, h, self.devicePixelRatioF(), self.dark, self.mode == 'research')
        previous = getattr(self, '_aurora_key', None)
        if previous != key:
            # Only keep the alternate mode at the same size, up to 4 MiB.
            if previous and previous[:-1] == key[:-1] and w*h*key[2]**2 <= 1024**2:
                self._alternate, self._aurora = self._aurora, self._alternate or aurora(*key)
            else:
                self._alternate, self._aurora = None, aurora(*key)
            self._aurora_key = key
        p.drawPixmap(8, 8, self._aurora)
        rail = self.sidebar.width() + 32
        divider = QLinearGradient(rail, 8, rail, self.height() - 8)
        peak = 30 if self.dark else 120
        divider.setColorAt(0, QColor(255, 255, 255, 0))
        divider.setColorAt(.5, QColor(255, 255, 255, peak))
        divider.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(QPen(divider, 1))
        p.drawLine(rail,8,rail,self.height()-8)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 30 if self.dark else 200), 1))
        p.drawPath(frame)
        p.end()
