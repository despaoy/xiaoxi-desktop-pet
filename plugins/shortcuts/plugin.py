import re
import uuid
from desktop_pet import platform_win
from desktop_pet.shortcut_links import scene_ids


class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.ctx.add_action('静音 / 恢复', lambda: platform_win.system_action('mute'), action_id='shortcuts.mute')
        self.ctx.add_action('音量 ＋', lambda: platform_win.system_action('volume_up'), action_id='shortcuts.volume_up')
        self.ctx.add_action('音量 −', lambda: platform_win.system_action('volume_down'), action_id='shortcuts.volume_down')
        self.ctx.add_action('锁定电脑', lambda: platform_win.system_action('lock'), action_id='shortcuts.lock')
        self.sync_actions()

    def sync_actions(self):
        registry = getattr(self.ctx.app, 'registry', None)
        if registry is None:
            return
        from desktop_pet.actions import Action
        registry.remove_prefix('shortcuts.item.')
        for item in self.items():
            registry.add(Action('shortcuts.item.'+item['id'], 'shortcuts', item['name'],
                lambda row=item:self.launch(row), 'shortcuts'))

    def items(self):
        return self.ctx.get('items', [])

    def save(self, items):
        previous = self.items()
        available = {row['id']: row for row in items if row['kind'] == '入口'}
        for row in items:
            if row['kind'] == '场景':
                ids = scene_ids(row, previous + items)
                row['entry_ids'] = list(dict.fromkeys(key for key in ids if key in available))
                row['target'] = ', '.join(available[key]['name'] for key in row['entry_ids'])
        self.ctx.set('items', items)
        self.sync_actions()

    def add_item(self, name, target):
        items = self.items()
        items.append({'id':uuid.uuid4().hex, 'name':name.strip(), 'target':target.strip().strip('"'), 'kind':'入口'})
        self.save(items)

    def launch(self, item):
        if item['kind'] == '入口':
            platform_win.open_target(item['target'])
        else:
            if 'entry_ids' in item:
                available = {x['id']: x for x in self.items() if x['kind'] == '入口'}
                ids = item['entry_ids']
                if not ids or any(key not in available for key in ids):
                    raise ValueError('场景暂无可用入口，请编辑后再启动')
                for key in ids:
                    platform_win.open_target(available[key]['target'])
                return
            available = {x['name']:x for x in self.items() if x['kind']=='入口'}
            targets = [x.strip() for x in re.split('[,，]', item['target']) if x.strip()]
            missing = [x for x in targets if x not in available]
            if missing:
                raise ValueError('场景中的入口已被改名或删除：' + '、'.join(missing))
            for name in targets:
                platform_win.open_target(available[name]['target'])

    def command(self, text):
        match = re.fullmatch(r'(?:添加快捷入口|添加快捷操作|添加按钮)\s+(.+?)\s*[|｜]\s*(.+)', text)
        if match:
            self.add_item(match[1], match[2])
            return f'已添加“{match[1]}”。在快捷操作页点击即可打开。'
