"""Pure summaries for a bounded, single-run record window."""
from decimal import Decimal
from functools import lru_cache
import math
import re
from statistics import median

from .training_goals import _finite, _kind, _phase, evaluate, scaled_value


_PATHS = ('checkpoint_path', 'ckpt_path', 'checkpoint.path', 'ckpt.path',
          'checkpoint', 'ckpt', 'checkpoint_file', 'saved_checkpoint', 'model_path', 'save_path')
_INVALID = re.compile(r'(?i)(?:tensor\(\s*)?[+-]?(?:nan|inf(?:inity)?)(?:\s*[,)].*)?')


def _checkpoint(row):
    # Only use a path explicitly attached to this observation, never a neighbouring save.
    fields = row.get('fields', {})
    for key in _PATHS:
        path = fields.get(key)
        if isinstance(path, str) and path.strip().lower() not in ('', 'none', 'null', 'false', 'true', '[已隐藏]'):
            return path.strip()[:512]
    return ''


def _best(records, goal, scale, old):
    metric, direction = goal['metric'], goal['direction']
    if not metric or direction not in ('min', 'max'):
        return {}
    sign = 1 if direction == 'max' else -1
    # The same step can receive a corrected metric or a later checkpoint path.
    if old and (old.get('epoch') is not None or old.get('step') is not None):
        if any((row.get('epoch'), row.get('step')) == (old['epoch'], old['step']) for row in records):
            old = {}
    best = old
    for row in records:
        scaled = scaled_value(row['values'].get(metric), scale)
        if scaled is None:
            continue
        if best and sign * scaled < sign * best['value']:
            continue
        path = _checkpoint(row)
        if best and scaled == best['value'] and (best['checkpoint'] or not path):
            continue
        best = dict(value=scaled, epoch=row.get('epoch'), step=row.get('step'), checkpoint=path)
    return best


def _gap(goal, best, comparable):
    if not best or goal['value'] is None:
        return ''
    unit = ' 个百分点' if goal['unit'] in ('%', '％') else goal['unit']
    now = Decimal(str(goal['value']))
    sign = 1 if goal['direction'] == 'max' else -1
    parts = []
    for name, ref in (('最佳', best['value']), ('目标', goal['target']),
                      ('基准', goal['baseline'] if comparable else None)):
        if ref is None:
            continue
        diff = (Decimal(str(ref)) - now) * sign
        if not diff:
            parts.append('与' + name + '持平')
        else:
            label = '距' if diff > 0 else '超过'
            parts.append(f'{label}{name} {abs(diff).normalize():.7g}{unit}')
    return ' · '.join(parts)


@lru_cache(maxsize=256)
def _series(key):
    name = key.lower().replace('-', '_')
    if re.search(r'(?:^|[./_])(?:best|max|min|threshold|clip)[./_]', name):
        return ''
    if re.search(r'(?:^|[./_])(?:grad(?:ient)?[./_]?norm|梯度范数)$', name):
        return 'grad'
    if re.search(r'(?:^|[./_])(?:loss|损失)$', name):
        return 'loss'
    return 'metric' if _kind(key)[0] != 'auto' else ''


def _anomaly(records, metric):
    series = {}
    # Require actual observations, not filled gaps. Keep phases separate when the
    # parser emitted both a generic name and a qualified name for the same value.
    for row in reversed(records[-32:]):
        fields = row.get('fields', row['values'])
        for key, raw in fields.items():
            kind = _series(key) or ('metric' if key == metric else '')
            if not kind or any(prefix + key in fields for prefix in ('train/', 'val/', 'test/')):
                continue
            if key not in series:
                if ((isinstance(raw, str) and _INVALID.fullmatch(raw.strip()))
                        or (type(raw) is float and not math.isfinite(raw))):
                    return f'{key} 出现非有限值'
                value = row['values'].get(key)
                if kind == 'grad' and _finite(value) and value < 0:
                    return f'{key} 范数为负，请检查记录'
                series[key] = []
            values = series[key]
            value = row['values'].get(key)
            if kind != 'metric' and len(values) < 8 and _finite(value):
                values.append((value, row.get('epoch'), row.get('step')))
    for key, points in series.items():
        if (_series(key) == 'loss' and _phase(key) != 'test' and len(points) >= 5
                and len({p[1:] for p in points[:5]}) == 5 and points[4][0] > 1e-8
                and points[0][0] > 1.5 * points[4][0]
                and all(a[0] > b[0] for a, b in zip(points[:4], points[1:5]))):
            return f'{key} 近 5 次记录持续上升，累计超过 50%'
        if len(points) < 8:
            continue
        current, *history = [point[0] for point in points]
        grad = _series(key) == 'grad'
        center = median(history)
        if center > 1e-8 and current > center * (10 if grad else 4):
            spread = median(abs(v - center) for v in history)
            if current > max(history) and current - center > 8 * spread:
                return f'{key} 突增，当前 {current:.5g}，前 7 次中位数 {center:.5g}'
        if all(v == current for v in history) and len(set(points)) == 8:
            if grad and current == 0:
                return f'{key} 连续 8 次为零，请检查梯度'
            if not grad and current > 0 and not re.search(r'(?i)(?:val|test|eval)', key):
                return f'{key} 连续 8 次不变，请检查记录精度或训练进度'
    return ''


@lru_cache(maxsize=256)
def _phase_metric(key):
    # Only explicitly qualified train/validation pairs are evidence of divergence.
    pair = re.fullmatch(r'(train(?:ing)?|val(?:id(?:ation)?)?|dev)[./_](\w+)', key.casefold())
    if pair and _kind(pair[2])[0] != 'auto':
        return pair[2], int(not pair[1].startswith('train'))


def _trend(records, goal, best, config):
    metric = goal['metric']
    if config.get('split') == 'test' or _phase(metric) == 'test':
        return ''
    observed, paired = set(), {}
    for row in reversed(records):
        epoch = row.get('epoch')
        if epoch is None:
            continue
        values = row['values']
        if (metric and _finite(values.get(metric)) and 'test/' + metric not in values):
            observed.add(epoch)
        for key, value in values.items():
            pair = _phase_metric(key)
            if not pair or not _finite(value):
                continue
            name, phase = pair
            if name not in paired and len(paired) >= 16:
                continue
            epochs = paired.setdefault(name, {})
            epochs.setdefault(epoch, {}).setdefault(phase, value)

    for name, epochs in paired.items():
        points = [v for v in epochs.values() if len(v) == 2][:5]
        if len(points) < 5:
            continue
        sign = 1 if _kind(name)[0] == 'max' else -1
        # Newest first. Require both streaks and material change to resist jitter.
        if all((a[k] - b[k]) * direction > 0 for a, b in zip(points, points[1:])
               for k, direction in ((0, sign), (1, -sign))) and all(
                abs(points[0][k] - points[-1][k]) > max(1e-8, .01 * abs(points[-1][k]))
                for k in (0, 1)):
            return f'过拟合迹象：近 5 个配对轮次的 {name} 训练表现改善，验证表现下降'
    best_epoch = best.get('epoch')
    if (config.get('metric') and best_epoch is not None
            and sum(epoch > best_epoch for epoch in observed) >= 20):
        return f'{metric} 已有 20 个记录轮次未刷新最佳，请检查收敛情况'
    return ''


def analyze(records, config, *, goal=None, previous=None):
    """Pass previous only within the same run. Never read model files or retain rows."""
    if goal is None:
        goal = evaluate(records, config)
    summary = dict(metric=goal['metric'], direction=goal['direction'], scale=int(config.get('scale', 1)),
                   split=config.get('split', 'auto'))
    old = previous or {}
    retained = old.get('best', {}) if all(old.get(k, 'auto' if k == 'split' else None) == v for k, v in summary.items()) else {}
    best = _best(records, goal, summary['scale'], retained)
    anomaly = _anomaly(records, goal['metric']) or _trend(records, goal, best, config)
    return dict(summary, best=best, anomaly=anomaly,
                gap=_gap(goal, best, config.get('comparable', False)))
