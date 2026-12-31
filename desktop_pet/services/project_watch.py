"""Read-only, opt-in discovery for one local project per session. Never import project code."""
from collections import deque
from fnmatch import fnmatchcase
import os
from pathlib import Path
import queue
import stat
import threading
import time

from .remote_sample import supported
from .training_goals import validate_config


_SKIP = {'__pycache__', 'node_modules', 'venv', 'site-packages', 'datasets', 'checkpoints', 'weights'}
_ENTRY = {'main.py', 'run.py', 'fit.py', 'finetune.py', 'train.sh', 'launch.py'}
_TEMPLATES = 'research.project_templates'


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verified(path):
    path = Path(path)
    if (not path.is_absolute() or path.drive.startswith(('\\', '/')) or path == path.parent
            or '..' in path.parts or ':' in str(path)[len(path.drive):] or path.is_reserved()):
        raise ValueError('请选择本地项目子目录，避免网络路径或磁盘根目录。')
    for part in (*reversed(path.parents), path):
        if _link(part.lstat()):
            raise ValueError('项目发现不跟随链接或重解析点。')
    return path


def _kind(name):
    stem, ext = os.path.splitext(name)
    if name in _ENTRY or (ext in ('.py', '.sh') and stem.startswith(('train', 'finetune'))):
        return 'entry'
    if ext in ('.yaml', '.yml', '.toml', '.ini') or (
            ext == '.json' and stem.startswith(('config', 'args', 'params', 'hparams', 'settings'))):
        return 'config'
    if supported(name) and stem not in ('requirements', 'license', 'readme', 'package', 'package-lock'):
        return 'logs'


def scan(root):
    """Bound the walk even on very large directories. Only inspect names and stat metadata."""
    root = verified(root)
    dirs = deque([(root, 0)])
    result = dict(root=root, logs=[], entry=[], config=[], partial=False)
    budget = 2048
    count = 0
    while dirs and budget and count < 96:
        folder, depth = dirs.popleft()
        count += 1
        try:
            if _link(folder.lstat()):
                continue
            with os.scandir(folder) as entries:
                for item in entries:
                    if not budget:
                        break
                    budget -= 1
                    name = item.name.lower()
                    if name.startswith('.') or name in _SKIP:
                        continue
                    try:
                        info = item.stat(follow_symlinks=False)
                    except OSError:
                        result['partial'] = True
                        continue
                    if _link(info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if depth < 4:
                            dirs.append((Path(item.path), depth+1))
                        else:
                            result['partial'] = True
                    elif stat.S_ISREG(info.st_mode):
                        kind = _kind(name)
                        if kind == 'logs':
                            result['logs'].append((info.st_mtime_ns, Path(item.path)))
                        elif kind and len(result[kind]) < 10:
                            result[kind].append(str(Path(item.path).relative_to(root)))
        except OSError:
            if folder == root:
                raise
            result['partial'] = True
    result['partial'] |= bool(dirs or not budget)
    result['logs'] = [path for _, path in sorted(result['logs'], reverse=True)]
    return result


def scan_async(root):
    output = queue.SimpleQueue()

    def work():
        try:
            output.put(scan(root))
        except (OSError, ValueError) as exc:
            output.put({'error': str(exc) if isinstance(exc, ValueError) else '无法访问项目目录，请检查路径和读取权限。'})

    threading.Thread(target=work, daemon=True, name='xiaoxi-project').start()
    return output


def pattern_for(path):
    if path.name.startswith('events.out.tfevents.'):
        return 'events.out.tfevents.*'
    return '*' + path.suffix if path.suffix.lower() in ('.log', '.out', '.jsonl') else path.name


class ProjectWatch:
    def __init__(self, research):
        self.research = research
        self.store = research.app.store
        saved = self.store.get(_TEMPLATES, {})
        self.templates = {}
        if isinstance(saved, dict):
            for name, config in list(saved.items())[:32]:
                if not isinstance(name, str) or not name.strip() or len(name) > 64:
                    continue
                try:
                    self.templates[name] = validate_config(config)
                except (TypeError, ValueError):
                    pass
        self.close()

    def save(self, name, config):
        name = name.strip()
        if not name or len(name) > 64:
            raise ValueError('请填写 1–64 个字符的模板名。')
        updated = self.templates.copy()
        if config is None:
            updated.pop(name, None)
        else:
            updated[name] = validate_config(dict(config, remember=False))
        if len(updated) > 32:
            raise ValueError('已达 32 个模板，请先移除不再使用的模板。')
        self.store.set(_TEMPLATES, updated)
        self.templates = updated

    def start(self, result, pattern, config):
        if not pattern or len(pattern) > 128 or any(c in pattern for c in '\\/:[]'):
            raise ValueError('请填写文件名规则，例如 train*.log。')
        self.config = validate_config(dict(config, remember=False))
        self.root = result['root']
        self.pattern = pattern.casefold()
        self.seen = set(result['logs'])
        self.pending = None
        self.due = time.monotonic() + 20
        self.status = '正在发现新日志 · ' + self.root.name

    def close(self):
        self.root = self.pending = None
        self.seen = set()
        self.config = {}
        self.status = ''

    def tick(self):
        if not self.root:
            return
        if self.pending is None:
            if time.monotonic() >= self.due:
                self.pending = scan_async(self.root)
            return
        try:
            result = self.pending.get_nowait()
        except queue.Empty:
            return
        self.pending = None
        self.due = time.monotonic() + 20
        if 'error' in result:
            self.status = result['error']
            return
        current = set(result['logs'])
        watching = {j['path'] for j in self.research.jobs.values() if not j['remote']}
        self.seen.intersection_update(current)
        self.seen.update(current & watching)
        self.status = '正在发现新日志 · ' + self.root.name
        for path in result['logs']:
            if path in self.seen or not fnmatchcase(path.name.casefold(), self.pattern):
                continue
            if len(self.research.jobs) >= 4:
                self.status = '监视名额已满，新日志将在有空位时接入。'
                break
            try:
                self.research._add(str(verified(path)), '', self.config)
            except (OSError, ValueError):
                self.status = '部分新日志无法接入，请检查文件和配置。'
                break
            self.seen.add(path)
        if result['partial']:
            self.status += ' · 仅扫描部分目录'
