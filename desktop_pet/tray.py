"""Qt tray actions run directly on the application thread."""
import logging
import time

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from desktop_pet import platform_win


class Tray:
    def __init__(self, app):
        self.app = app
        self.last_toggle = float('-inf')
        self.menu = QMenu()
        self.toggle_action = self.menu.addAction('显示角色')
        self.toggle_action.triggered.connect(self.toggle)
        self.menu.addAction('召回到当前屏幕', lambda: self._dispatch('recall'))
        self.menu.addAction('打开功能小屋', lambda: self._dispatch('hub'))
        self.startup = self.menu.addAction('开机自启')
        self.startup.setCheckable(True)
        self.startup.triggered.connect(lambda: self._dispatch('startup'))
        self.menu.addSeparator()
        self.menu.addAction('退出小汐', lambda: self._dispatch('exit'))
        self.menu.aboutToShow.connect(self._refresh_menu)
        icon = QIcon(str(app.resource('assets/ui/app-icon.png')))
        self.icon = QSystemTrayIcon(icon, app.root)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activate)
        self.refresh()
        # Explorer can still be starting at login. Let Qt register when available.
        self.icon.show()

    @property
    def visible(self):
        return self.icon.isVisible() and QSystemTrayIcon.isSystemTrayAvailable()

    def refresh(self):
        hidden = self.app.pet_hidden or self.app.pet_occluded
        self.toggle_action.setText('显示角色' if hidden else '隐藏角色（后台运行）')
        self.icon.setToolTip('小汐桌宠 · 点击显示角色' if hidden else '小汐桌宠 · 点击隐藏角色')

    def _refresh_menu(self):
        self.refresh()
        enabled = platform_win.startup_enabled()
        self.startup.setText('开机自启' if enabled is not None else '开机自启（读取失败）')
        self.startup.setEnabled(enabled is not None)
        self.startup.setChecked(enabled is True)

    def _activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle()

    def toggle(self):
        now = time.monotonic()
        if now - self.last_toggle >= .45:
            self.last_toggle = now
            self._dispatch('toggle')

    def _dispatch(self, action):
        try:
            self.app.handle_tray(action)
        except Exception:
            logging.exception('Tray operation failed')

    def close(self):
        self.icon.hide()
        self.icon.setContextMenu(None)
        self.menu.close()
        self.icon.deleteLater()
        self.menu.deleteLater()
