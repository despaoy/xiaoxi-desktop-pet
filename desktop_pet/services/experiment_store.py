"""Local, bounded numeric experiment history. No SSH access or raw log storage."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time

from .log_parser import _SECRET
from .training_analysis import _checkpoint, analyze
from .training_goals import _finite, evaluate

_RUNS, _POINTS, _TOTAL = 500, 2048, 65536
_TEXT = dict(tags=256, notes=2048, git=128, seed=64)
_PARAMS = {'lr', 'learning_rate', 'batch_size', 'weight_decay', 'dropout', 'optimizer',
           'model', 'dataset', 'scheduler', 'momentum', 'warmup_epochs', 'batch size', 'learning rate'}


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _metadata(data):
    if not isinstance(data, dict) or data.keys() - (_TEXT.keys() | {'params', 'parent'}):
        raise ValueError('不支持的实验字段')
    for key, limit in _TEXT.items():
        text = data.get(key, '')
        if not isinstance(text, str) or len(text) > limit or '\0' in text:
            raise ValueError(f'{key} 最多 {limit} 个字符')
    parent = data.get('parent')
    if parent is not None and (type(parent) is not int or not 0 < parent < 2**63):
        raise ValueError('父实验编号无效')
    params = data.get('params', {})
    if not isinstance(params, dict) or len(params) > 64:
        raise ValueError('超参数需为最多 64 项的 JSON 对象')
    for k, v in params.items():
        if (not isinstance(k, str) or not k.strip() or len(k) > 96
                or not (v is None or isinstance(v, bool) or _finite(v)
                        or isinstance(v, str) and len(v) <= 256)):
            raise ValueError('超参数仅支持短文本、数字、开关或空值')
    packed = _json(params)
    if len(packed.encode()) > 8192 or _SECRET.search(packed):
        raise ValueError('超参数超过 8 KiB 或含敏感字段')


def _infer(rows):
    meta = dict.fromkeys(_TEXT, '')
    params = meta['params'] = {}
    for row in rows:
        for key, value in row['fields'].items():
            key = key.lower()
            if value is None or value == '[已隐藏]' or _SECRET.search(key) or _SECRET.search(str(value)):
                continue
            if key in ('git_commit', 'git_sha', 'commit_hash', 'git', 'seed', 'random_seed'):
                slot = 'seed' if 'seed' in key else 'git'
                if not meta[slot]:
                    meta[slot] = str(value)[:_TEXT[slot]]
            elif key in _PARAMS or key.startswith(('params.', 'hparams.', 'hyperparameters.')):
                name = key.split('.', 1)[-1]
                if (len(params) < 64 and name.strip() and len(name) <= 96 and
                        (_finite(value) or isinstance(value, bool) or isinstance(value, str) and len(value) <= 256)):
                    params.setdefault(name, value)
    while len(_json(params).encode()) > 8192:
        params.popitem()
    return meta


def _point(row, metric):
    values = {}
    for key, value in row['values'].items():
        if _finite(value) and not _SECRET.search(key) and (len(values) < 32 or key == metric):
            values[key] = value
    fields = values.copy()
    path = _checkpoint(row)
    if path and not _SECRET.search(path):
        fields['checkpoint'] = path.replace('\\', '/').split('/')[-1]
    return dict(epoch=row['epoch'], step=row['step'], values=values,
                fields=fields, events=[], dropped=0)


def _fingerprint(job, rows):
    sample = job.get('sample', {})
    data = sample.get('data', b'')
    last = rows[-1]
    return dict(inode=sample.get('inode'), size=sample.get('size', len(data)),
                tail=sha256(data[-256:]).hexdigest(), length=min(256, len(data)),
                tag=sha256(str(last.get('tag', '')).encode()).hexdigest() if last.get('tag') else '',
                epoch=last['epoch'], step=last['step'], run=last['run'])


def _continues(old, new, sample):
    if old['inode'] != new['inode'] or old['size'] > new['size']:
        return False
    if old['tag'] and new['tag'] and old['tag'] != new['tag']:
        return False
    length = old['length']
    end = old['size'] - sample.get('offset', 0)
    if length and end >= length and sha256(sample['data'][end-length:end]).hexdigest() != old['tail']:
        return False
    if new['run'] > old['run']:
        return False
    for axis in ('epoch', 'step'):
        a, b = old[axis], new[axis]
        if a is not None and b is not None and a != b:
            return b > a
    return True


class ExperimentStore:
    def __init__(self, directory):
        self.path = Path(directory) / 'experiments.sqlite3'

    @contextmanager
    def _db(self, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS runs(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, fingerprint TEXT,
                        updated REAL, summary TEXT, meta TEXT, manual TEXT DEFAULT '{}',
                        parent INTEGER REFERENCES runs(id) ON DELETE SET NULL);
                    CREATE INDEX IF NOT EXISTS sources ON runs(source,id);
                    CREATE TABLE IF NOT EXISTS points(
                        seq INTEGER PRIMARY KEY, owner INTEGER REFERENCES runs(id) ON DELETE CASCADE,
                        coord TEXT, data TEXT, UNIQUE(owner,coord));
                    CREATE INDEX IF NOT EXISTS history ON points(owner,seq);
                    COMMIT;
                """)
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db

    def save(self, job):
        records = job['records']
        if not records:
            return None
        rows = [r for r in records if r['run'] == records[-1]['run']]
        source = sha256(_json([job['remote'].casefold(), str(job['path'])]).encode()).hexdigest()
        fingerprint = _fingerprint(job, rows)
        config = {k: v for k, v in job['config'].items() if k != 'pattern'}
        goal = evaluate(rows, config)
        with self._db(True) as db:
            previous = db.execute('SELECT * FROM runs WHERE source=? ORDER BY id DESC LIMIT 1',
                                  (source,)).fetchone()
            if previous and not _continues(json.loads(previous['fingerprint']), fingerprint, job.get('sample', {})):
                previous = None
            if not previous:
                if db.execute('SELECT count(*) FROM runs').fetchone()[0] >= _RUNS:
                    raise ValueError('实验库已满，请先导出并删除不再需要的实验')
                run_id = db.execute('INSERT INTO runs(source) VALUES(?)', (source,)).lastrowid
            else:
                run_id = previous['id']
            prior = json.loads(previous['summary']) if previous else {}
            old = json.loads(previous['fingerprint']) if previous else {}
            delta = rows
            # Only the previous last coordinate can be extended by an appended event.
            if old and (old['epoch'] is not None or old['step'] is not None):
                for i in range(len(rows)-1, -1, -1):
                    point = rows[i]
                    if point['step'] != old['step']:
                        continue
                    if point['epoch'] == old['epoch']:
                        delta = rows[i:]
                        break
                    # train(step) + val(epoch,step) become a single richer coordinate.
                    if old['epoch'] is None:
                        db.execute("DELETE FROM points WHERE owner=? AND coord=?",
                                   (run_id, f"None:{old['step']}"))
                        delta = rows[i:]
                        break
            meta = _infer(delta)
            if previous:
                saved = json.loads(previous['meta'])
                meta['params'].update(saved['params'])
                meta.update({k: saved[k] for k in _TEXT if saved[k]})
                if len(meta['params']) > 64 or len(_json(meta['params']).encode()) > 8192:
                    meta['params'] = saved['params']
            analysis = analyze(rows, config, goal=goal, previous=prior.get('analysis') or job.get('analysis'))
            best = analysis['best'] = analysis['best'].copy()
            if best:
                path = best['checkpoint']
                best['checkpoint'] = '' if _SECRET.search(path) else path.replace('\\', '/').split('/')[-1]
            summary = dict(name=config.get('name') or job['filename'], filename=job['filename'],
                           remote=job['remote'], run=prior.get('run', fingerprint['run']),
                           status=job['log'].get('status') or '', config=config, goal=goal, analysis=analysis)
            db.execute('UPDATE runs SET updated=?,fingerprint=?,summary=?,meta=? WHERE id=?',
                       (time.time(), _json(fingerprint), _json(summary), _json(meta), run_id))
            for row in delta:
                point = _point(row, goal['metric'])
                packed = _json(point)
                coord = f"{point['epoch']}:{point['step']}"
                if coord == 'None:None':
                    coord = sha256(packed.encode()).hexdigest()
                db.execute('''INSERT INTO points(owner,coord,data) VALUES(?,?,?)
                              ON CONFLICT(owner,coord) DO UPDATE SET data=excluded.data
                              WHERE data != excluded.data''', (run_id, coord, packed))
            db.execute('''DELETE FROM points WHERE owner=? AND seq <=
                          (SELECT seq FROM points WHERE owner=? ORDER BY seq DESC LIMIT 1 OFFSET ?)''',
                       (run_id, run_id, _POINTS))
            extra = db.execute('SELECT count(*) FROM points').fetchone()[0] - _TOTAL
            if extra > 0:
                db.execute('DELETE FROM points WHERE seq IN (SELECT seq FROM points ORDER BY seq LIMIT ?)', (extra,))
            return run_id

    @staticmethod
    def _summary(row):
        if row is None:
            raise ValueError('实验不存在或已删除')
        return (json.loads(row['summary']) | json.loads(row['meta']) | json.loads(row['manual'])
                | dict(id=row['id'], updated=row['updated'], parent=row['parent']))

    def list_runs(self, limit=200):
        with self._db() as db:
            return [self._summary(row) for row in db.execute(
                'SELECT * FROM runs ORDER BY updated DESC,id DESC LIMIT ?', (max(0, min(limit, _RUNS)),))]

    def detail(self, id):
        with self._db() as db:
            item = self._summary(db.execute('SELECT * FROM runs WHERE id=?', (id,)).fetchone())
            item['records'] = [dict(json.loads(row[0]), run=item['run']) for row in db.execute(
                'SELECT data FROM points WHERE owner=? ORDER BY seq', (id,))]
            return item

    def edit(self, id, metadata):
        _metadata(metadata)
        with self._db(True) as db:
            row = db.execute('SELECT manual,parent FROM runs WHERE id=?', (id,)).fetchone()
            if not row:
                raise ValueError('实验不存在或已删除')
            manual = json.loads(row['manual']) | metadata
            parent = current = manual.pop('parent', row['parent'])
            while current is not None:
                if current == id:
                    raise ValueError('父实验不能形成循环')
                link = db.execute('SELECT parent FROM runs WHERE id=?', (current,)).fetchone()
                if not link:
                    raise ValueError('父实验不存在')
                current = link[0]
            db.execute('UPDATE runs SET manual=?,parent=? WHERE id=?', (_json(manual), parent, id))

    def delete(self, id):
        with self._db(True) as db:
            if not db.execute('DELETE FROM runs WHERE id=?', (id,)).rowcount:
                raise ValueError('实验不存在或已删除')
