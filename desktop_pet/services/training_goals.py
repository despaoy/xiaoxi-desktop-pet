"""Per-job metric selection and goal comparisons, without inferring units."""
from decimal import Decimal
from functools import lru_cache
import math
import re

from .log_parser import parser_names, validate_pattern


_FORMATS = ('auto', 'text', 'txt', 'log', 'json', 'jsonl', 'csv', 'tsv', 'tensorboard', 'regex')
_LIMITS = dict(name=64, metric=128, unit=16, source=160, protocol=160, pattern=512)
_DEFAULTS = dict.fromkeys(_LIMITS, '') | dict(direction='auto', split='auto', scale=1, target=None, baseline=None,
                                            comparable=False, format='auto', total=None,
                                            remember=False, alerts=True)
_HIGHER = set('acc accuracy oa macc top1 top5 iou miou dice map ap ap50 ap75 f1 auc auroc '
              'precision recall psnr ssim bleu rouge ndcg r2 准确率 精度'.split())
_LOWER = set('loss rmse mse mae mape error cer wer fid lpips emd chamfer latency perplexity '
             'flops params 损失 误差'.split())


@lru_cache(maxsize=256)
def _kind(key):
    """Return direction and selection priority for common metric tags."""
    parts = re.findall(r'[a-z0-9\u4e00-\u9fff]+', key.casefold())
    if not parts or set(parts).intersection(('best', 'max', 'min', 'avg', 'std', 'delta', 'weight')):
        return 'auto', 99
    direction = 'auto'
    for part in reversed(parts):
        if part in _LOWER:
            direction = 'min'
            break
        if part in _HIGHER:
            direction = 'max'
            break
    tags = set(parts)
    if tags.intersection(('val', 'valid', 'validation', 'eval', 'dev')):
        rank = 0
    elif tags.intersection(('train', 'training')):
        rank = 4
    else:
        rank = 2
    return direction, rank + int('loss' in tags or '损失' in tags)


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


SPLITS = {'auto': '根据指标识别', 'train': '训练集', 'val': '验证集', 'test': '测试集', 'unknown': '未标明'}
_PHASES = dict(train='train', training='train', val='val', valid='val', validation='val',
               dev='val', test='test', testing='test')


@lru_cache(maxsize=512)
def _phase(metric):
    tags = {_PHASES[token] for token in re.findall('[a-z]+', metric.casefold()) if token in _PHASES}
    return next(iter(tags)) if len(tags) == 1 else ''


def split_label(config, metric=''):
    split = config.get('split', 'auto')
    inferred = _phase(metric or config.get('metric', ''))
    if split == 'auto':
        return SPLITS.get(inferred, '未标明')
    if inferred and inferred != split:
        return '未标明'
    return SPLITS.get(split, '未标明')


def _series(records, metric, split):
    # A named phase is authoritative. Plain metrics remain usable in legacy logs.
    if not metric or _phase(metric):
        return metric
    keys = {p: p + '/' + metric for p in ('val', 'train', 'test')}
    seen = {p for p, name in keys.items() if any(name in r['values'] for r in records)}
    if not seen:
        return metric
    if split in keys:
        return keys[split]
    if len(seen) == 1:
        qualified = keys[next(iter(seen))]
        if all(metric not in row['values'] or qualified in row['values'] for row in records):
            return qualified
    if len(seen) > 1:
        return next(name for p, name in keys.items() if p in seen)
    return metric


def validate_config(config):
    if not isinstance(config, dict) or config.keys() - _DEFAULTS.keys():
        raise ValueError('训练配置包含不支持的选项')
    result = _DEFAULTS | config
    for key, limit in _LIMITS.items():
        value = result[key]
        if not isinstance(value, str) or len(value) > limit or any(c in value for c in '\0\r\n'):
            raise ValueError(f'{key} 必须为不超过 {limit} 字符的单行文本')
        if key != 'pattern':
            result[key] = value.strip()
    for key in ('comparable', 'alerts', 'remember'):
        if type(result[key]) is not bool:
            raise ValueError('开关设置无效')
    if result['format'] not in _FORMATS and result['format'] not in parser_names():
        raise ValueError('未知训练日志格式，请检查解析器')
    if result['format'] == 'regex':
        validate_pattern(result['pattern'])
    total = result['total']
    if total is not None and (type(total) is not int or not 1 <= total <= 2147483647):
        raise ValueError('总量须为正整数，最大为 2147483647')
    if not _finite(result['scale']) or result['scale'] not in (1, 100):
        raise ValueError('请选择 ×1 或 ×100')
    result['scale'] = int(result['scale'])
    split = result['split']
    if not isinstance(split, str) or split not in SPLITS:
        raise ValueError('请选择有效的评测集')
    if split in ('train', 'val', 'test') and _phase(result['metric']) not in ('', split):
        raise ValueError('指标名称与评测集冲突，请核对训练、验证和测试指标')
    if result['direction'] not in ('auto', 'max', 'min'):
        raise ValueError('请选择指标优化方向')
    for key in ('target', 'baseline'):
        if result[key] is not None and not _finite(result[key]):
            raise ValueError('目标和基准必须为有限数值')
        if result[key] is not None and not result['metric']:
            raise ValueError('设置目标或基准前，请指定主指标')
    compare = result['target'] is not None or (result['baseline'] is not None and result['comparable'])
    if compare and result['direction'] == 'auto' and _kind(result['metric'])[0] == 'auto':
        raise ValueError('请为该指标选择越高越好或越低越好')
    return result


def _choose(records, split='auto'):
    candidates = {}
    for row in reversed(records):
        events = row.get('events', ())
        excluded = {k for e in events if e.get('phase') in ('mixed', 'test')
                    for k in e.get('fields', {}) if not k.lower().startswith('train_')}
        for key, value in row['values'].items():
            if split in ('train', 'val', 'test') and _phase(key) not in ('', split):
                continue
            # Target-domain observations are for explicit review, never automatic selection.
            if key in candidates or not _finite(value) or key.casefold().startswith('target/'):
                continue
            if split != 'test' and (key in excluded or _phase(key) == 'test' or key.lower().startswith('test/')):
                continue
            direction, rank = _kind(key)
            if direction == 'auto':
                continue
            if any(event.get('phase') in ('val', 'eval', 'validation') and key in event['fields']
                   for event in row.get('events', ())):
                rank %= 2
            candidates[key] = rank + (8 if row.get('epoch') is None and row.get('step') is None else 0)
    return min(candidates, key=candidates.get, default='')


def _summary(goal, comparable):
    if goal['value'] is None:
        return '等待该指标的有效记录' if goal['metric'] else '等待可识别的指标'
    value = Decimal(str(goal['value']))
    sign = 1 if goal['direction'] == 'max' else -1
    unit = ' 个百分点' if goal['unit'] in ('%', '％') else goal['unit']
    notes = []
    if goal['target'] is not None:
        margin = (value - Decimal(str(goal['target']))) * sign
        goal['met'] = margin >= 0
        notes.append('已达到目标' if goal['met'] else f'距目标 {(-margin).normalize():.8g}{unit}')
    if goal['baseline'] is not None:
        if comparable:
            delta = (value - Decimal(str(goal['baseline']))) * sign
            label = '优于基线' if delta > 0 else '落后基线'
            notes.append(f'{label} {abs(delta).normalize():.8g}{unit}' if delta else '与基线持平')
        else:
            notes.append('对照条件未确认，仅供参考')
    return ' · '.join(notes)


def scaled_value(value, scale):
    """One conversion for current, best and plotted values. Preserve zero."""
    if not _finite(value):
        return None
    if scale == 1:
        return value
    scaled = float(Decimal(str(value)) * scale)
    return scaled if math.isfinite(scaled) else None


def latest_observations(records, metric, scale):
    """Skip sparse rows, but yield None for an explicitly invalid observation."""
    for row in reversed(records):
        if metric in row['values'] or metric in row.get('fields', {}):
            yield row, scaled_value(row['values'].get(metric), scale)


def evaluate(records, config):
    """Use the latest actual observation in the supplied run, with its own coordinates."""
    cfg = _DEFAULTS | config
    split = cfg['split']
    metric = cfg['metric'] or _choose(records, split)
    metric = _series(records, metric, split)
    direction = cfg['direction'] if cfg['direction'] != 'auto' else _kind(metric)[0]
    goal = {k: cfg[k] for k in ('unit', 'target', 'baseline', 'source', 'protocol')}
    goal.update(metric=metric, direction=direction, value=None, epoch=None, step=None, met=None)
    for row, value in latest_observations(records, metric, int(cfg['scale'])):
        if value is not None:
            goal.update(value=float(value), epoch=row.get('epoch'), step=row.get('step'))
        break
    goal['summary'] = _summary(goal, cfg['comparable'])
    return goal
