"""Bounded, per-source history. Records are replaced, never mutated under a viewer."""
from collections import deque
import math
import re

from .log_parser import parse_records, table_format
from .remote_sample import decode_header, HEADER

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
        # Detect JSON terminal records here for both incremental and whole-file reads.
        terminal = last and last['fields'].get('status') in ('done', 'failed')
        followup = terminal and (event['fields'] == last['events'][-1]['fields'] or
                                 (_matches(last, epoch, step) and (event.get('phase') == 'save'
                                  or any(k in event['fields'] for k in ('checkpoint', 'ckpt', 'checkpoint_path')))))
        if last and (event.get('restart') or (terminal and not followup)
                     or (new_tag and tag and tag != new_tag) or earlier_epoch or (earlier_step and not advanced)):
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
    # A .log/.out file can actually be a table. Resolve its schema before slicing
    # off earlier rows so an incremental window never treats data as field names.
    header = ''
    if not tb and fmt in ('csv', 'tsv', 'auto'):
        header = sample.get('header', '')
        if isinstance(header, bytes):
            header = decode_header(header)
        if not header and not offset:
            header = decode_header(data[:HEADER+1].partition(b'\n')[0])
        if fmt == 'auto':
            fmt = table_format(header) or fmt
        if fmt not in ('csv', 'tsv'):
            header = ''
    previous = old.get('data', b'')
    overlap = len(previous) - (offset - old.get('offset', 0))
    sample['table_header'] = header
    append = (old.get('inode') == sample['inode'] and sample['size'] >= old['size']
              and old.get('table_header', '') == header
              and 0 < overlap <= len(previous) and previous[-overlap:] == data[:overlap])
    # Parse full windows for framed formats and for files with an unfinished last line.
    incremental = (append and previous.endswith((b'\n', b'\r')) and not tb
                   and fmt != 'json' and not data.lstrip().startswith(b'['))
    sample['terminal'] = None
    if tb:
        from .tb_reader import read_events
        events = read_events(data, truncated=bool(offset))
    else:
        window = data[overlap:] if incremental else data
        cut = bool(offset and not incremental)

        def parse(block, truncated):
            return parse_records(block, format=fmt, pattern=config['pattern'],
                                 header=header, truncated=truncated)

        if fmt in ('text', 'auto', 'log', 'txt', 'regex'):
            # Only complete text lines can delimit runs. JSON fields and tabular
            # notes may quote terminal messages from unrelated experiments.
            if cut:
                window = window.partition(b'\n')[2]
            events = []
            if incremental:
                sample['terminal'] = old.get('terminal')
            restart = incremental and bool(old.get('terminal'))
            block = bytearray()

            def flush():
                if block:
                    batch = parse(bytes(block), False)
                    if batch:
                        if restart:
                            batch[0]['restart'] = True
                        sample['terminal'] = None
                        events.extend(batch)
                    block.clear()

            for line in window.splitlines(keepends=True):
                marker = (not line.lstrip().startswith((b'{', b'[{'))
                          and terminal.search(line.decode('utf8', 'replace')))
                block.extend(line)
                if marker:
                    # The final line can contain the last batch's metrics as well.
                    flush()
                    sample['terminal'] = marker.lastgroup
                    restart = True
            flush()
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
