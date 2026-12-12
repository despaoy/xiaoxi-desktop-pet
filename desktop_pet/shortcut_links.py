"""Stable scene references, including names saved by older versions."""
import re


def scene_ids(scene, entries):
    if 'entry_ids' in scene:
        return list(scene['entry_ids'])
    by_name = {row['name']: row['id'] for row in entries if row['kind'] == '入口'}
    return [by_name[name.strip()] for name in re.split('[,，]', scene.get('target', ''))
            if name.strip() in by_name]
