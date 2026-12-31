"""Normalize bounded log samples. No file access, timers or retained training data."""
from collections.abc import Mapping
import csv
import io
import json
import math
import re

_BUILTINS = {'auto', 'text', 'txt', 'log', 'json', 'jsonl', 'csv', 'tsv', 'regex', 'tensorboard'}
_PLUGINS = {}
_RAW_LIMIT = 4096
_FIELD_LIMIT = 128
_ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
_SECRET = re.compile(
    r'(?i)(?:password|passwd|pwd\b|token(?!s|_count|_rate|_per|ization)|api[-_ ]?key|access[-_ ]?key|secret|authorization|'
    r'cookie|bearer\s|private[-_ ]?key|://[^/\s]+:[^/\s]+@|sk-[A-Za-z0-9_-]{12,}|密码|密钥|令牌)')
_NUMBER = r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?'
_NUMERIC = re.compile(_NUMBER + r'%?')
_PAIR = re.compile(
    r'''(?ix)(?<![\w./@-])(?P<key>learning\ rate|batch\ size|[^\W\d][\w./@%-]{0,95})["']?\s*[:=：]\s*
    (?P<value>[0-9]{1,16}\s*/\s*[0-9]{1,16}|"[^"\r\n]*"|'[^'\r\n]*'|\[[^\]\r\n]*\]|[^\s,;|}\]]+)''')
_LOOSE = re.compile(
    r'(?i)(?<![\w./@-])(?P<key>global_step|epoch|step|iter(?:ation)?|round|train_loss|val_loss|'
    r'loss|accuracy|acc(?:@?\d+)?|miou|lr|rmse|mae|f1|轮次|步数|损失|准确率)(?:\s*\[\s*|\s+)(?P<value>'
    + _NUMBER + r'%?(?:\s*/\s*\d+)?|[+-]?(?:nan|inf(?:inity)?))(?![\w.])')
_RATIO = re.compile(r'\s*([0-9]{1,16})\s*/\s*([0-9]{1,16})\s*')
_TAG = re.compile(r'(?i)\b(?:train|training|val|validation|test|eval|info)\s*:\s*(?=[^\W\d][\w./@%-]{0,95}\s*[:=：])')
_EPOCH_STEP = re.compile(r'(?i)\bepoch\s*[:=]?\s*\[\s*\d+\s*\]\s*\[\s*(\d+\s*/\s*\d+)\s*\]')
_PHASE = re.compile(r'(?i)\b(train(?:ing)?|val(?:idation)?|eval|test|save|system)\b')
_ALIASES = {
    'epoch': ('epoch', 'epoch_idx', 'epoch_num', 'round', '轮次'),
    'step': ('global_step', 'globalstep', 'globaloptstep', 'step', 'iteration', 'iter', 'steps', '步数'),
    'total_epochs': ('total_epochs', 'max_epochs', 'num_epochs', 'epochs', 'max_epoch', 'total_epoch'),
    'total_steps': ('total_steps', 'max_steps', 'max_iters', 'total_iters', 'num_steps', 'total_step'),
    'run': ('run_id', 'run', 'trial_id', 'session_id'),
    'phase': ('phase', 'split', 'stage', 'mode'),
}


def register_parser(name, callback):
    """Register trusted plugin code. callback(line) returns a field mapping or None."""
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,47}', name):
        raise ValueError('解析器名称须为小写英文、数字、点、短横线或下划线')
    if name in _BUILTINS or name in _PLUGINS or not callable(callback):
        raise ValueError('解析器名称已占用或回调无效')
    _PLUGINS[name] = callback


def unregister_parser(name):
    _PLUGINS.pop(name, None)


def parser_names():
    return tuple(sorted(_PLUGINS))


def _compile(pattern):
    # PCRE2 limits apply inside each match, even in the background sampling thread.
    from PySide6.QtCore import QRegularExpression
    if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 512:
        raise ValueError('请填写不超过 512 字符的正则表达式')
    if '(*' in pattern or '(?R' in pattern or '(?0' in pattern:
        raise ValueError('不支持递归或匹配控制指令')
    expr = QRegularExpression('(*LIMIT_MATCH=5000)(*LIMIT_DEPTH=100)' + pattern)
    if not expr.isValid() or expr.captureCount() > 64 or not any(expr.namedCaptureGroups()):
        raise ValueError(r'请检查正则表达式并使用命名捕获，例如 step=(?P<step>\d+)')
    return expr


def validate_pattern(pattern):
    _compile(pattern)


def _scalar(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if not isinstance(value, str):
        return value if value is None or isinstance(value, (float, bool, int)) else str(value)[:512]
    value = value.strip()
    if len(value) <= 64 and _NUMERIC.fullmatch(value):
        if value.isdecimal():
            return int(value)
        number = float(value.rstrip('%'))
        if math.isfinite(number):
            return number
    return value[:512]


def _flatten(data, fields, prefix='', depth=0):
    if depth > 8:
        return
    pairs = data.items() if isinstance(data, Mapping) else enumerate(data)
    for key, value in pairs:
        if len(fields) >= _FIELD_LIMIT:
            return
        name = (prefix + str(key).strip())[:128]
        if not name or _SECRET.search(name):
            continue
        if isinstance(value, (Mapping, list)):
            _flatten(value, fields, name + '.', depth + 1)
        else:
            fields[name] = ('[已隐藏]' if isinstance(value, str) and _SECRET.search(value) else
                            value[:128] if isinstance(value, str) and name.lower() in _ALIASES['run'] else
                            _scalar(value))


# Multiword labels must be captured before the generic "Acc: ..." matcher.
_LABEL = re.compile(
    r'(?i)\b(?:(best|train|val|test|overall|mean\s+class)\s+(acc(?:uracy)?|loss)'
    r'|target\(([\w.-]{1,64})\)|train(acc|loss))(?=\s*[:=：])')
_BEST_AT = re.compile(r'(?i)\(\s*epoch\s*[:=]?\s*(\d+)\s*\)')


def _label(match):
    group, field, domain, train = match.groups()
    if domain:
        return f'target/{domain}/acc'
    if train:
        return 'train_' + train.lower()
    return '_'.join(group.lower().split()) + '_' + field.lower()


def _text(line):
    line = _LABEL.sub(_label, _TAG.sub('', line))
    if 'best' in line.lower():
        line = _BEST_AT.sub(r'best_epoch=\1', line)
    values = {}
    for regex in (_PAIR, _LOOSE):
        for match in regex.finditer(line):
            key, value = match.groups()
            values.setdefault(key, value.strip('[]\'"'))
    if pair := _EPOCH_STEP.search(line):
        values.setdefault('step', pair[1])
    return values


def _event(data, raw):
    # Sensitive CSV columns have their names only in the header, never in the raw row.
    if _SECRET.search(raw) or any(_SECRET.search(str(name)) for name in data):
        raw = '[敏感内容已隐藏]'
    fields = {}
    _flatten(data, fields)
    if not fields:
        return None
    keys = {}
    for name in fields:
        key = name.lower().replace('-', '_')
        keys[key] = name
        keys.setdefault(key.rsplit('.', 1)[-1], name)

    def lookup(tag):
        return next((fields[keys[k]] for k in _ALIASES[tag] if k in keys), None)

    def coordinate(tag):
        total_key = 'total_' + tag + 's'
        value, total = lookup(tag), lookup(total_key)
        if isinstance(value, str):
            ratio = _RATIO.fullmatch(value)
            if ratio:
                value, total = map(int, ratio.groups())
        if type(total) in (int, float) and 0 < total <= 2**53 and int(total) == total:
            fields[total_key] = int(total)
        if type(value) in (int, float) and 0 <= value <= 2**53 and int(value) == value:
            return int(value)
        return None

    phase = lookup('phase')
    # Optimizer warnings can report one-based coordinates alongside zero-based
    # progress lines. Keep the diagnostic but don't advance or restart a run.
    diagnostic = re.search(r'(?i)\b(?:amp\s+)?skipped optimizer (?:update|step)\b', raw[:256])
    if diagnostic and not raw.startswith('{'):
        return dict(epoch=None, step=None, fields=fields, phase='system', run='', raw=raw[:_RAW_LIMIT])
    # Epoch summaries can mix source training and several target evaluations.
    # Their 'Val Loss' label does not qualify every other field as validation.
    if not phase and re.search(r'(?i)\btarget(?:notta)?\(', raw[:4096]):
        phase = 'mixed'
    if not phase:
        prefix = _PHASE.search(raw[:80]) if not raw.startswith('{') else None
        phase = prefix[1] if prefix else next((k for k in ('val', 'eval', 'test', 'train')
                                               if any(n.startswith((k+'_', k+'/', k+'.')) for n in keys)), '')
    phase = str(phase).lower()[:48]
    phase = {'training': 'train', 'validation': 'val', 'eval': 'val'}.get(phase, phase)
    run = lookup('run')
    return dict(epoch=coordinate('epoch'), step=coordinate('step'), fields=fields,
                phase=phase, run=str(run)[:128] if run is not None else '',
                raw=raw[:_RAW_LIMIT] + ('…' if len(raw) > _RAW_LIMIT else ''))


def _table(text, header, delimiter):
    lines = io.StringIO(text, newline='')
    reader = csv.reader(lines, delimiter=delimiter, skipinitialspace=True, strict=True)
    try:
        names = next(csv.reader([header], delimiter=delimiter)) if header else next(reader)
        names = [name.strip() for name in names]
        if not names or len(set(names)) != len(names) or not all(names):
            raise ValueError('表头为空或列名重复，请检查日志的第一行')
        while True:
            pos = lines.tell()
            row = next(reader)
            if len(row) != len(names) or row == names:
                continue
            yield dict(zip(names, row)), text[pos:lines.tell()].rstrip('\r\n')
    except (StopIteration, csv.Error):
        return  # A write may still be in progress.


def _objects(data):
    if isinstance(data, list):
        return (obj for obj in data if isinstance(obj, dict))
    if isinstance(data, dict):
        for key in ('log_history', 'records', 'history', 'events'):
            if isinstance(data.get(key), list):
                return (obj for obj in data[key] if isinstance(obj, dict))
        return (data,)
    return ()


def table_format(first):
    """Detect the schema at the file boundary, never from an arbitrary tail row."""
    first = first.strip()
    if not first.startswith(('{', '[')) and not re.search('[:=]', first):
        for delim, name in [(',', 'csv'), ('\t', 'tsv'), (';', 'csv')]:
            if delim in first and any(n.strip(' "\'').lower() in _ALIASES['epoch'] + _ALIASES['step']
                                      for n in first.split(delim)):
                return name
    return None


def _rows(text, kind, pattern, header):
    first = header or text.partition('\n')[0].strip()
    if kind == 'auto':
        kind = table_format(first) or kind
    if kind in ('csv', 'tsv'):
        delim = '\t' if kind == 'tsv' else (';' if first.count(';') > first.count(',') else ',')
        yield from _table(text, header, delim)
        return
    if kind in ('auto', 'json') and text.startswith(('{', '[')):
        try:
            document = json.loads(text)
        except (ValueError, RecursionError):
            pass
        else:
            for obj in _objects(document):
                yield obj, text if obj is document else json.dumps(obj, ensure_ascii=False)
            return
    parser = _PLUGINS.get(kind)
    expr = _compile(pattern) if kind == 'regex' else None
    if parser is None and kind not in _BUILTINS:
        raise ValueError('未知的日志解析器，请确认插件已加载')
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if parser is not None:
            data = parser(line)
        elif expr:
            match = expr.match(line[:_RAW_LIMIT])
            if not match.isValid():
                raise ValueError('正则匹配超出安全限制，请简化表达式')
            data = {key: match.captured(key) for key in expr.namedCaptureGroups()
                    if key and match.hasCaptured(key)} if match.hasMatch() else None
        elif kind in ('json', 'jsonl') or (kind == 'auto' and line.startswith(('{', '[{'))):
            try:
                for obj in _objects(json.loads(line)):
                    yield obj, line
            except (ValueError, RecursionError):
                pass
            continue
        else:
            data = _text(line)
        if data:
            yield data, line


def parse_records(data: bytes, *, format='auto', pattern='', header='', truncated=False):
    """Parse a file sample. Set truncated when its first line starts outside the sample."""
    kind = format.lower()
    if kind == 'tensorboard':
        from .tb_reader import read_events
        return read_events(data, truncated)
    if truncated and kind == 'json' and data.rstrip().endswith(b']'):
        # The rolling tail of a pretty-printed history array may begin inside
        # a nested object. Accept only a suffix that parses up to the final ].
        for i, boundary in enumerate(re.finditer(rb'}\s*,\s*(?={)', data)):
            if i >= 8:
                break  # Bound retries even on deeply nested or corrupt input.
            candidate = b'[' + data[boundary.end():]
            try:
                json.loads(candidate)
            except (ValueError, RecursionError):
                continue
            data, truncated = candidate, False
            break
    if truncated:
        data = data.partition(b'\n')[2]
    if isinstance(header, bytes):
        header = header.decode('utf-8-sig', errors='replace')
    text = _ANSI.sub('', data.decode('utf-8-sig', errors='replace')).strip(' \r\n')
    if '\x00' in text:
        raise ValueError('非文本日志，请使用相符的解析器')
    records = []
    for row, raw in _rows(text, kind, pattern, header.strip(' \r\n')):
        if not isinstance(row, Mapping):
            raise ValueError('自定义解析器须返回字段映射或 None')
        event = _event(row, raw)
        if event:
            records.append(event)
    return records
