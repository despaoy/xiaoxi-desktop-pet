import importlib.util
import json
import logging
import sqlite3
import time
from pathlib import Path

API_VERSION = 1


def plugin_entry(manifest, info):
    plugin_id = info['id']
    if not isinstance(plugin_id, str) or not plugin_id.strip():
        raise ValueError('无效插件 ID')
    if info.get('api_version') != API_VERSION:
        raise ValueError('插件 API 版本不兼容')
    source = (manifest.parent / info.get('entry', 'plugin.py')).resolve()
    if not source.is_relative_to(manifest.parent.resolve()):
        raise ValueError('插件入口必须位于插件目录')
    if not source.is_file():
        raise FileNotFoundError(source)
    return plugin_id, source


def load_plugin_class(plugin_id, source):
    spec = importlib.util.spec_from_file_location(f'pet_plugin_{plugin_id}', source)
    if not spec or not spec.loader:
        raise ValueError(f'无法加载插件入口：{source.name}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, 'Plugin', None)):
        raise ValueError(f'插件缺少 Plugin 类：{plugin_id}')
    return module.Plugin


class PluginContext:
    def __init__(self, app, plugin_id):
        self.app = app
        self.plugin_id = plugin_id

    def get(self, key, default=None):
        return self.app.store.get(f'plugin.{self.plugin_id}.{key}', default)

    def set(self, key, value):
        self.app.store.set(f'plugin.{self.plugin_id}.{key}', value)

    @property
    def parent(self):
        """Native dialogs use the host root."""
        return getattr(self.app, 'root', None)

    def notify(self, title, body, actions=None):
        self.app.notify(title, body, actions)

    def add_action(self, label, callback, *, action_id=None, category=None, enabled=lambda: True):
        registry = getattr(self.app, 'registry', None)
        if registry is not None:
            from .actions import Action, CATEGORIES
            self.app.plugin_action_count = getattr(self.app, 'plugin_action_count', 0) + 1
            return registry.add(Action(action_id or f'{self.plugin_id}.{self.app.plugin_action_count}',
                category or (self.plugin_id if self.plugin_id in CATEGORIES else 'settings'),
                label, callback, self.plugin_id, enabled))

    def emit(self, event):
        """Optional character event; harmless if companion support is disabled."""
        events = getattr(self.app, 'events', None)
        if events is not None:
            events.publish('character', event)
            return
        # Standalone plugin hosts using the original v1 callback.
        handler = getattr(self.app, 'react', None)
        if handler:
            handler(event)


class PluginManager:
    def __init__(self, app, directory):
        self.app = app
        self.directory = Path(directory)
        self.records = []
        self.plugins = {}
        self.retry_after = {}

    def load(self):
        disabled = self.app.store.get('disabled_plugins', [])
        seen = set()
        for manifest in sorted(self.directory.glob('*/plugin.json')):
            record = {'id': manifest.parent.name, 'name': manifest.parent.name, 'status': '未加载'}
            try:
                info = json.loads(manifest.read_text(encoding='utf-8'))
                record.update(info)
                plugin_id, source = plugin_entry(manifest, info)
                if plugin_id in seen:
                    raise ValueError('插件 ID 重复')
                seen.add(plugin_id)
                if plugin_id in disabled:
                    record['status'] = '已停用'
                else:
                    plugin_cls = load_plugin_class(plugin_id, source)
                    plugin = plugin_cls(PluginContext(self.app, plugin_id))
                    self.plugins[plugin_id] = plugin
                    record['status'] = '运行中'
            except Exception as exc:
                logging.exception('Plugin load failed')
                record['status'] = '错误：' + str(exc)
            self.records.append(record)

    def call(self, method, *args):
        for plugin_id, plugin in list(self.plugins.items()):
            if method == 'tick' and time.monotonic() < self.retry_after.get(plugin_id, 0):
                continue
            handler = getattr(plugin, method, None)
            if handler:
                try:
                    handler(*args)
                except Exception as exc:
                    logging.exception('Plugin %s failed in %s', plugin_id, method)
                    if method == 'tick' and isinstance(exc, sqlite3.OperationalError):
                        retry = any(code in str(exc).lower() for code in ('locked', 'busy'))
                        if retry:
                            self.retry_after[plugin_id] = time.monotonic() + 5
                            self._status(plugin_id, '数据库忙，5 秒后重试')
                            continue
                    if method == 'tick':
                        self.plugins.pop(plugin_id, None)
                        self.retry_after.pop(plugin_id, None)
                    self._status(plugin_id, '错误：' + str(exc))
                else:
                    if method == 'tick' and self.retry_after.pop(plugin_id, None) is not None:
                        self._status(plugin_id, '运行中')

    def _status(self, plugin_id, status):
        for record in self.records:
            if record['id'] == plugin_id:
                record['status'] = status

    def command(self, text):
        for plugin in self.plugins.values():
            handler = getattr(plugin, 'command', None)
            if handler:
                try:
                    result = handler(text)
                    if result:
                        return result
                except Exception as exc:
                    logging.exception('Command failed')
                    return '未完成：' + str(exc)
        return '暂时不认识这条指令。可以试试：每60分钟提醒我休息 / 10分钟后提醒我喝水 / 开始25分钟专注 / 添加待办 买牛奶 / 添加快捷入口 工作文件夹 | C:\\Work'
