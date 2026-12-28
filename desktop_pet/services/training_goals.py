"""Per-job metric selection and goal comparisons, without inferring units."""
from decimal import Decimal
from functools import lru_cache
import math
import re

from .log_parser import parser_names, validate_pattern


_FORMATS = ('auto', 'text', 'txt', 'log', 'json', 'jsonl', 'csv', 'tsv', 'tensorboard', 'regex')
_LIMITS = dict(name=64, metric=128, unit=16, source=160, protocol=160, pattern=512)
_DEFAULTS = dict.fromkeys(_LIMITS, '') | dict(direction='auto', scale=1, target=None, baseline=None,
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


def _choose(records):
    candidates = {}
    for row in reversed(records):
        for key, value in row['values'].items():
            if key in candidates or not _finite(value):
                continue
            direction, rank = _kind(key)
            if direction == 'auto':
                continue
            if any(event.get('phase') in ('val', 'eval', 'validation') and key in event['fields']
                   for event in row.get('events', ())):
                rank %= 2
            candidates[key] = rank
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


def evaluate(records, config):
    """Use the latest actual observation in the supplied run, with its own coordinates."""
    cfg = _DEFAULTS | config
    metric = cfg['metric'] or _choose(records)
    direction = cfg['direction'] if cfg['direction'] != 'auto' else _kind(metric)[0]
    goal = {k: cfg[k] for k in ('unit', 'target', 'baseline', 'source', 'protocol')}
    goal.update(metric=metric, direction=direction, value=None, epoch=None, step=None, met=None)
    for row in reversed(records):
        value = row['values'].get(metric)
        if metric not in row['values'] and metric not in row.get('fields', {}):
            continue  # Sparse evaluation. Use the last step that reported this metric.
        if not _finite(value):
            break  # Explicit invalid observation supersedes an earlier valid value.
        scaled = float(Decimal(str(value)) * int(cfg['scale']))
        if math.isfinite(scaled):
            goal.update(value=scaled, epoch=row.get('epoch'), step=row.get('step'))
        break
    goal['summary'] = _summary(goal, cfg['comparable'])
    return goal
