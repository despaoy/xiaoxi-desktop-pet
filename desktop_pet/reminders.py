"""Local reminder schedules; legacy minute intervals remain readable."""
from datetime import datetime, timedelta
import math

REPEAT_LABELS = {'none': '不重复', 'daily': '每天', 'weekdays': '工作日（周一至周五）',
                 'weekly': '每周', 'interval': '自定义间隔'}


def clock_due(now, hour, minute, day=None):
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError('时间须在 00:00 到 23:59 之间')
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day == '今天' and due <= now:
        raise ValueError('今天的这个时间已经过去，请选择未来时间')
    if day == '明天' or due <= now:
        due += timedelta(days=1)
    return due


def repeat_kind(item):
    return item.get('repeat', 'interval' if item.get('interval') else 'none')


def reminder_time(item):
    due = datetime.fromisoformat(item['due'])
    if due.tzinfo is not None:
        raise ValueError('提醒须使用本机时间')
    kind = repeat_kind(item)
    if kind not in REPEAT_LABELS:
        raise ValueError('重复规则无效')
    if kind == 'interval':
        minutes = item.get('interval')
        if (isinstance(minutes, bool) or not isinstance(minutes, (int, float))
                or not math.isfinite(minutes) or not .001 <= minutes <= 525600):
            raise ValueError('重复间隔无效')
    return due


def next_due(item, after):
    """First scheduled occurrence strictly after after, without catch-up bursts."""
    due = reminder_time(item)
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
    if kind == 'interval':
        try:
            return f"每 {item.get('interval'):g} 分钟"
        except (ValueError, TypeError):
            return '间隔无效'
    return REPEAT_LABELS.get(kind, '规则无效') if isinstance(kind, str) else '规则无效'
