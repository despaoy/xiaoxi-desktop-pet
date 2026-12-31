"""Bounded, read-only local and SSH training log windows. Never publish raw samples."""
import os
from pathlib import Path

from . import remote_sample


def validate_source(path: str, alias: str = '') -> None:
    if alias != '':
        remote_sample.validate_remote(alias, path)
        return
    if not isinstance(path, str) or not path or '\0' in path or len(path) > 4096:
        raise ValueError('请选择本地日志')
    source = Path(path)
    if (not source.is_absolute() or source.drive.startswith(('\\', '/'))
            or ':' in path[len(source.drive):] or source.is_reserved()
            or not remote_sample.supported(source.name)):
        raise ValueError('请选择本地日志（.log、.txt、.out、.json、.jsonl、.csv、.tsv 或 TensorBoard 事件）')


def _local(path, previous):
    if not path.is_file():
        return {'error': '日志不存在或不是普通文件，请检查后重新选择。'}
    with path.open('rb') as stream:
        info = os.fstat(stream.fileno())
        size = info.st_size
        same = previous.get('inode') == info.st_ino
        old_size = previous.get('size', 0)
        if same and size == old_size and info.st_mtime_ns == previous.get('mtime'):
            return previous
        offset = max(0, size - remote_sample.WINDOW)
        header = ''
        table = path.suffix.lower() in ('.csv', '.tsv')
        if table or (offset and path.suffix.lower() in ('.log', '.txt', '.out')):
            line = stream.readline(min(size, remote_sample.HEADER + 1)).split(b'\n', 1)[0]
            if len(line) > remote_sample.HEADER and table:
                return {'error': '表头超过 8 KiB，无法识别列名。'}
            if table or (len(line) <= remote_sample.HEADER and any(d in line for d in (b',', b';', b'\t'))):
                header = remote_sample.decode_header(line)
        # Read the bounded local window on changes. A matching 256-byte suffix
        # cannot prove that earlier metrics or the table schema were not rewritten.
        stream.seek(offset)
        data = stream.read(size - offset)
        if len(data) != size - offset:
            return {'error': '采样过程中日志发生变化，稍后重试。'}
    return dict(inode=info.st_ino, size=size, mtime=info.st_mtime_ns,
                data=data, gpu='', offset=offset, header=header)


def _remote_window(result):
    if 'error' in result:
        return result
    return dict(result, offset=result['size'] - len(result['data']), header=result.get('header', ''))


def sample_many(alias, sources):
    """The previous sample belongs to its own (alias, path), never a neighbouring job."""
    if not sources:
        return []
    if not alias or len(sources) == 1:
        return [sample(path, alias, previous) for path, previous in sources]
    return [_remote_window(result) for result in remote_sample.read_many(alias, sources)]


def sample(path, alias='', previous=None):
    """Pass the preceding sample of this same source. offset > 0 means a cut prefix."""
    previous = previous or {}
    if alias != '':
        return _remote_window(remote_sample.read_remote(alias, path, previous))
    try:
        path = os.fspath(path)
        validate_source(path)
        return _local(Path(path), previous)
    except ValueError as exc:
        return {'error': str(exc)}
    except (OSError, TypeError):
        return {'error': '日志读取失败，请检查访问权限。'}
