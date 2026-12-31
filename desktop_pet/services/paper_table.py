"""Export selected local experiment snapshots without reading logs or checkpoint files."""
import csv
from decimal import Decimal
import io
import json
import re
from statistics import mean, stdev

from .training_goals import _finite, split_label


def run_split(run):
    return split_label(run['config'], run['goal'].get('metric', ''))


def _groups(runs, aggregate):
    groups = {}
    for index, run in enumerate(runs):
        cfg, goal = run['config'], run['goal']
        key = index
        split = run_split(run)
        if (aggregate and split != '未标明' and run['status'] == 'done' and run['seed'].strip()
                and cfg.get('name') and goal.get('protocol') and run['params']
                and goal.get('metric') and _finite(goal['value'])):
            key = (split, cfg['name'], run['git'], json.dumps(run['params'], sort_keys=True),
                   cfg.get('scale'), cfg.get('comparable'), cfg.get('total'),
                   *(goal.get(k) for k in ('protocol', 'source', 'metric', 'direction',
                                           'unit', 'baseline', 'target', 'epoch', 'step')))
        groups.setdefault(key, []).append(run)
    for group in groups.values():
        # Multiple trials of one seed must never bias the average or be silently discarded.
        seeds = [r['seed'].strip() for r in group]
        if len({int(s) if re.fullmatch(r'[+-]?[0-9]{1,64}', s) else s for s in seeds}) != len(group):
            for run in group:
                yield [run]
        else:
            yield group


def _number(value):
    if not _finite(value):
        return ''
    return str(value) if type(value) is int else f'{value:.8g}'


def _row(group):
    run = group[0]
    cfg, goal = run['config'], run['goal']
    direction, baseline = goal.get('direction'), goal.get('baseline')
    values = [r['goal']['value'] for r in group]
    value = mean(values) if len(group) > 1 else values[0]
    gain = ''
    if cfg.get('comparable') and _finite(baseline) and _finite(value) and direction in ('min', 'max'):
        delta = Decimal(str(value)) - Decimal(str(baseline))
        gain = f'{(delta if direction == "max" else -delta).normalize():.8g}' if delta else '0'
    best = [r['analysis'].get('best', {}).get('value') for r in group]
    params = json.dumps(run['params'], sort_keys=True, ensure_ascii=False) if run['params'] else ''
    ids = ', '.join(str(r['id']) for r in group if 'id' in r)
    return [run['name'], {'done': '完成', 'failed': '失败'}.get(run['status'], '未确认完成'),
            ', '.join(r['seed'] for r in group), str(len(group)), run_split(run), goal.get('metric'),
            {'max': '越高越好', 'min': '越低越好'}.get(direction, ''), goal.get('unit'),
            _number(goal.get('epoch')), _number(goal.get('step')), _number(value),
            _number(stdev(values)) if len(group) > 1 else '',
            _number(mean(best)) if all(map(_finite, best)) else '',
            _number(goal.get('target')), _number(baseline), gain, params,
            goal.get('protocol'), goal.get('source'), run['git'], ids]


_HEADER = ['实验', '状态', '种子', 'n', '评测集', '指标', '方向', '单位', 'Epoch', 'Step', '最近值均值',
           '样本标准差', '最佳值均值', '目标', '基准', '最近值改善量', '超参数', '评测协议', '基准来源', 'Git', '实验编号']
_TEX = str.maketrans({c: '\\' + c for c in '#$%&_{}'} | {
    '\\': r'\textbackslash{}', '^': r'\textasciicircum{}', '~': r'\textasciitilde{}',
    '<': r'\textless{}', '>': r'\textgreater{}', '|': r'\textbar{}',
})


def _csv_cell(s):
    if s.startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')) and not re.fullmatch(
            r'-[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', s):
        return "'" + s
    return s


def table_rows(runs, aggregate=False):
    """Return a compact table. Positive gain means improvement in the configured direction."""
    rows = [_row(group) for group in _groups(runs, aggregate)]
    if not rows:
        raise ValueError('请先选择实验。')
    headers = _HEADER if any(row[3] != '1' for row in rows) else [s.removesuffix('均值') for s in _HEADER]
    columns = [col for col in zip(headers, *rows) if any(col[1:]) or col[0] in ('指标', '最近值均值', '最近值')]
    return [[re.sub(r'[\x00-\x1f\u2028\u2029]+', ' ', (s or '').replace('\ufeff', '')).strip()
              for s in row] for row in zip(*columns)]


def render(runs, fmt, aggregate=False):
    return serialize(table_rows(runs, aggregate), fmt)


def serialize(table, fmt):
    if fmt == 'csv':
        stream = io.StringIO(newline='')
        csv.writer(stream).writerows(map(_csv_cell, row) for row in table)
        return stream.getvalue()
    if fmt == 'markdown':
        table = [table[0], ['---'] * len(table[0]), *table[1:]]
        return ''.join('| ' + ' | '.join(re.sub(r'([\\|*_\[\]~<>$\x60&])', r'\\\1', s)
                                         for s in row) + ' |\n' for row in table)
    if fmt == 'latex':
        lines = [r'% Requires graphicx and Chinese font support', r'\resizebox{\linewidth}{!}{%',
                 r'\begin{tabular}{' + 'l' * len(table[0]) + '}', r'\hline']
        for i, row in enumerate(table):
            lines.append(' & '.join(s.translate(_TEX) for s in row) + r' \\')
            if not i:
                lines.append(r'\hline')
        return '\n'.join([*lines, r'\hline', r'\end{tabular}%', '}', ''])
    raise ValueError('请选择 Markdown、CSV 或 LaTeX。')
