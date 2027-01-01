"""Menu-only presentation and metric budgets; no usage or business state."""
import re

SHORTCUT_LABELS = {
    'companion.idle': '回到待机', 'companion.wave': '挥手问好',
    'companion.nod': '轻轻点头', 'companion.think': '想一想', 'productivity.reminder': '添加提醒',
    'productivity.todo': '添加待办', 'shortcuts.mute': '静音切换',
    'shortcuts.volume_up': '音量增加', 'shortcuts.volume_down': '音量降低',
    'usage.today': '今日排行', 'settings.history': '通知记录',
}
SHORTCUT_ICONS = {
    'companion.idle': 'moon', 'companion.nod': 'nod',
    'companion.wave': 'wave', 'companion.think': 'think',
    'productivity.focus': 'clock', 'productivity.reminder': 'bell',
    'productivity.todo': 'check', 'shortcuts.mute': 'speaker',
    'shortcuts.volume_up': 'speaker', 'shortcuts.volume_down': 'speaker',
    'usage.today': 'chart', 'settings.dnd': 'moon', 'settings.history': 'bell',
}


def shortcut_presentation(action_id, title):
    """Use meaningful action labels, not an ellipsis over the operation/state.

    Only fixed known aliases are shortened. Dynamic pause/resume/break titles
    remain verbatim; an unfamiliar future label expands the metric budget.
    """
    title = ' '.join(str(title).split())
    if action_id == 'productivity.focus':
        minutes = re.fullmatch(r'开始 (\d+) 分钟专注', title)
        label = title
        if minutes:
            label = '开始专注' if minutes[1] == '25' else f'专注{minutes[1]}分'
    elif action_id == 'settings.dnd':
        label = {'开启免打扰': '开启免扰', '关闭免打扰': '关闭免扰'}.get(title, title)
    else:
        label = SHORTCUT_LABELS.get(action_id, title)
    return label, SHORTCUT_ICONS.get(action_id, 'heart')


def arc_metrics(screen_width, count):
    # 8 px screen margin per side, 4 px card inset and 4 px label padding per side.
    width = min(352, screen_width - 16)
    return width, max(1, (width - 8) // count - 8)


def wrap_label(text, measure, width):
    """Keep every character on constrained screens instead of hiding meaning."""
    lines, current = [], ''
    for character in str(text):
        if current and measure(current + character) > width:
            lines.append(current)
            current = character
        else:
            current += character
    if current:
        lines.append(current)
    return lines or ['']
