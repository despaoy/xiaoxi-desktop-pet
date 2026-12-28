"""Bounded, per-source history. Records are replaced, never mutated under a viewer."""
from collections import deque
import math
import re

from .log_parser import parse_records

MAX_POINTS = 180
MAX_EVENTS = 96
MAX_HISTORY_BYTES = 1024 * 1024
_KEYS = {'epoch', 'step', 'iter', 'global_step', 'iteration', 'total_epochs', 'total_steps',
         'timestamp', 'time', 'run', 'run_id', 'phase'}
_NUMBER = re.compile(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?%?')


def numeric(fields):
    for k, value in fields.items():
        if k.lower() in _KEYS or isinstance(value, bool):
            continue
        if isinstance(value, str) and len(value) < 64 and _NUMBER.fullmatch(value):
            value = value.rstrip('%')
        try:
            number = float(value)
        except (OverflowError, TypeError, ValueError):
            continue
        if math.isfinite(number):
            yield k, number


def _matches(row, epoch, step):
    if step is not None and row['step'] is not None:
        return step == row['step'] and (epoch is None or row['epoch'] in (None, epoch))
    # Epoch-only evaluations cannot be assigned to an arbitrary minibatch.
    return step is row['step'] is None and epoch is not None and row['epoch'] == epoch


def assemble(events, history=(), *, reset=False):
    rows = deque(history, maxlen=MAX_POINTS)
    last = rows[-1] if rows and not reset else None
    run = rows[-1]['run'] + int(reset) if rows else 1
    tag = last.get('tag', '') if last else ''
    epoch_high = next((r['epoch'] for r in reversed(rows)
                       if r['run'] == run and r['epoch'] is not None), None)
    step_high = next((r['step'] for r in reversed(rows)
                      if r['run'] == run and r['step'] is not None), None)
    for event in events:
        epoch, step = event.get('epoch'), event.get('step')
        new_tag = event.get('run') or ''
        # A per-epoch batch index can legitimately reset when the epoch advances.
        earlier_epoch = epoch is not None and epoch_high is not None and epoch < epoch_high
        earlier_step = step is not None and step_high is not None and step < step_high
        advanced = epoch is not None and epoch_high is not None and epoch > epoch_high
        if last and (event.get('restart') or (new_tag and tag and tag != new_tag) or earlier_epoch or (earlier_step and not advanced)):
            run += 1
            last, epoch_high, step_high, tag = None, None, None, ''
        tag = new_tag or tag
        if epoch is not None:
            epoch_high = epoch
        if step is not None or advanced:
            step_high = step
        same = last and _matches(last, epoch, step)
        if same:
            rows.pop()
            if epoch is None:
                epoch = last['epoch']
        parts = (last['events'][:] if same else [])
        parts.append(dict(phase=event.get('phase') or '', fields=event['fields'], raw=event.get('raw', '')))
        dropped = last.get('dropped', 0) if same else 0
        if len(parts) > MAX_EVENTS:
            parts.pop(0)
            dropped += 1
        if same and not dropped:
            fields = last['fields'].copy()
            incoming = parts[-1:]
        else:
            fields, incoming = {}, parts
        for part in incoming:
            # A validation loss must not replace the training-loss series.
            phase = part['phase']
            fields.update(part['fields'])
            if phase in ('train', 'val', 'test'):
                for key, value in part['fields'].items():
                    if key.lower() not in _KEYS and not key.lower().startswith((phase + '_', phase + '.', phase + '/')):
                        fields[phase + '/' + key] = value
        values = dict(numeric(fields))
        last = dict(epoch=epoch, step=step, run=run, tag=tag, events=parts, fields=fields,
                    values=values, dropped=dropped)
        rows.append(last)
    return list(rows)


def bounded(rows):
    # Keep a single checkpoint intact. A stream of verbose nodes must not grow
    # towards 180 * 96 * 4096 characters per job.
    budget = MAX_HISTORY_BYTES
    for i in range(len(rows) - 1, -1, -1):
        events = rows[i]['events']
        budget -= sum(len(e['raw'].encode('utf-8', 'replace')) + 96 * len(e['fields']) for e in events)
        if budget < 0:
            return rows[min(i+1, len(rows)-1):]
    return rows


def decode(sample, config, path, old, history, terminal):
    """Use an overlapping rolling window to distinguish append, rewrite and rotation."""
    data = sample['data']
    fmt = config['format']
    tb = fmt == 'tensorboard' or (fmt == 'auto' and 'tfevents' in path.name.lower())
    if fmt == 'auto' and path.suffix.lower() in ('.csv', '.tsv', '.json'):
        fmt = path.suffix.lower()[1:]
    offset = sample.get('offset', 0)
    previous = old.get('data', b'')
    overlap = len(previous) - (offset - old.get('offset', 0))
    append = (old.get('inode') == sample['inode'] and sample['size'] >= old['size']
              and 0 < overlap <= len(previous) and previous[-overlap:] == data[:overlap])
    # Parse full windows for framed formats and for files with an unfinished last line.
    incremental = (append and previous.endswith((b'\n', b'\r')) and not tb
                   and fmt != 'json' and not data.lstrip().startswith(b'['))
    if tb:
        from .tb_reader import read_events
        events = read_events(data, truncated=bool(offset))
    else:
        window = data[overlap:] if incremental else data
        cut = bool(offset and not incremental)
        header = sample.get('header', '')
        if not header and fmt in ('csv', 'tsv') and not offset:
            header = data.partition(b'\n')[0]

        def parse(block, truncated):
            return parse_records(block, format=fmt, pattern=config['pattern'],
                                 header=header, truncated=truncated)

        events = []
        if fmt in ('text', 'auto', 'log', 'txt'):
            # Standalone end/failure lines delimit runs even if the next run starts higher.
            restart = bool(incremental and old.get('ended'))
            block = bytearray()
            for line in window.splitlines(keepends=True):
                if not line.lstrip().startswith((b'{', b'[')) and terminal.search(line.decode('utf8', 'replace')):
                    batch = parse(bytes(block), cut) if block else []
                    if batch and restart:
                        batch[0]['restart'] = True
                    events.extend(batch)
                    restart, cut = True, False
                    block.clear()
                else:
                    block.extend(line)
            batch = parse(bytes(block), cut) if block else []
            if batch and restart:
                batch[0]['restart'] = True
            events.extend(batch)
        else:
            events = parse(window, cut)
    if append and not incremental:
        # Re-read the last partial record rather than counting it twice.
        # For binary records, incomplete frames have not been emitted.
        if offset == old.get('offset', 0):
            start = old.get('window_run', 1)
            rows = assemble(events)
            for r in rows:
                r['run'] += start - 1
            return ([r for r in history if r['run'] < start] + rows)[-MAX_POINTS:], start
        # A rolling binary/partial window may overlap earlier samples.
        rows = assemble(events)
        if history and rows:
            shift = max(0, history[-1]['run'] - rows[-1]['run'])
            for row in rows:
                row['run'] += shift
        return rows, rows[0]['run'] if rows else 1
    start = old.get('window_run', 1) if append else (history[-1]['run']+1 if history else 1)
    if not events and not append:
        return [], start
    return assemble(events, history, reset=bool(history and not append)), start
