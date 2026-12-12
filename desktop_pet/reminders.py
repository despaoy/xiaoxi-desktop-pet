"""Local reminder schedules; legacy minute intervals remain readable."""
from datetime import datetime, timedelta

REPEAT_LABELS = {'none': '不重复', 'daily': '每天', 'weekdays': '工作日（周一至周五）',
                 'weekly': '每周', 'interval': '自定义间隔'}


def repeat_kind(item):
    return item.get('repeat', 'interval' if item.get('interval') else 'none')


def next_due(item, after):
    """First scheduled occurrence strictly after after, without catch-up bursts."""
    due = datetime.fromisoformat(item['due'])
    kind = repeat_kind(item)
    if kind == 'none':
        return None
    if due > after:
        return due
    if kind == 'interval':
        step = timedelta(minutes=item['interval'])
        return due + step * (int((after - due) // step) + 1)
    if kind == 'weekly':
        return due + timedelta(days=7 * ((after - due).days // 7 + 1))
    candidate = due.replace(year=after.year, month=after.month, day=after.day)
    if candidate <= after:
        candidate += timedelta(days=1)
    if kind == 'weekdays':
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
    return candidate


def repeat_label(item):
    kind = repeat_kind(item)
    return f"每 {item.get('interval', 0):g} 分钟" if kind == 'interval' else REPEAT_LABELS.get(kind, '不重复')
