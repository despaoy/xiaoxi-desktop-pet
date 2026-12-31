"""Read-only SSH probe. Only explicit local Host aliases, never raw credentials."""
import os
from pathlib import Path
import re
import shlex
import subprocess
from threading import Timer


WINDOW = 65536
HEADER = 8192
GPU = 8192


def supported(name):
    return (name.lower().endswith(('.log', '.txt', '.out', '.json', '.jsonl', '.csv', '.tsv'))
            or name.startswith('events.out.tfevents.'))


def decode_header(raw):
    return raw.decode('utf-8-sig', 'replace').rstrip('\r\n')


def validate_remote(alias, path):
    if not isinstance(alias, str) or not re.fullmatch(r'[a-zA-Z0-9][\w.-]{0,62}', alias, re.ASCII):
        raise ValueError('请输入 SSH 配置中的主机别名')
    if (not isinstance(path, str) or len(path) > 1024 or '..' in path.split('/')
            or not re.fullmatch(r'/(?:[\w.-]+/)*[\w.-]+', path)
            or not supported(path.rsplit('/', 1)[-1])):
        raise ValueError('请输入 Linux 日志绝对路径，支持文本、JSON、CSV、TSV 和 TensorBoard 事件')
    try:
        config = (Path.home() / '.ssh/config').read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        raise ValueError('无法读取 ~/.ssh/config，请先配置 SSH 别名') from None
    for line in config.splitlines():
        host = re.match(r'^\s*Host(?:\s+|\s*=\s*)(.*)', line.split('#', 1)[0], re.I)
        if host and alias.lower() in host[1].lower().split():
            return
    raise ValueError('请使用 ~/.ssh/config 中显式定义的 Host 别名')


# Read a fixed window from one descriptor even when the log rotates mid-sample.
_PROBE = r"""
import os, stat, subprocess, sys, zlib
def sample(path, prior, gpu):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode):
            raise OSError
        start = max(0, s.st_size - 65536)
        header = b''
        table = path.lower().endswith(('.csv', '.tsv'))
        if table or (start and path.lower().endswith(('.log', '.txt', '.out'))):
            first = os.read(fd, min(s.st_size, 8193)).split(b'\n', 1)[0]
            if table and len(first) > 8192:
                raise ValueError
            if table or (len(first) <= 8192 and any(d in first for d in (b',', b';', b'\t'))):
                header = first
        os.lseek(fd, start, 0)
        data = os.read(fd, s.st_size - start)
        if len(data) != s.st_size - start:
            raise OSError
        if prior:
            inode, size, checksum = map(int, prior)
            if s.st_ino == inode and start < size <= s.st_size:
                # Verify the whole reused window. A matching short suffix can hide
                # rewritten earlier epochs. At most one extra window is read locally.
                prefix = max(0, size - 65536)
                os.lseek(fd, prefix, 0)
                leading = os.read(fd, start - prefix)
                n = size - start
                if len(leading) == start - prefix and zlib.crc32(leading + data[:n]) == checksum:
                    data = data[n:]
                    start = size
    finally:
        os.close(fd)
    frame = b'X2 %d %d %d %d %d %d\n' % (s.st_ino, s.st_size, s.st_mtime_ns, len(gpu), len(header), start)
    return frame + gpu + header + data

gpu = b''
try:
    uid = os.getuid()
    rows = subprocess.check_output(['nvidia-smi',
        '--query-compute-apps=pid,used_memory', '--format=csv,noheader,nounits'],
        stderr=subprocess.DEVNULL, timeout=2)
    used = None
    for row in rows.splitlines() if len(rows) <= 65536 else ():
        pid, _, memory = row.partition(b',')
        pid, memory = pid.strip(), memory.strip()
        if not (pid.isdigit() and len(pid) <= 10 and memory.isdigit() and len(memory) <= 12):
            continue
        try:
            if os.stat(b'/proc/' + pid).st_uid == uid:
                used = (used or 0) + int(memory)
        except OSError:
            continue
    if used is not None:
        gpu = b'user,account,N/A,%d,N/A,N/A' % used
except (AttributeError, OSError, subprocess.SubprocessError):
    pass

def probe(path, prior):
    try:
        return sample(path, prior, gpu)
    except OSError:
        return b'ERR'
    except ValueError:
        return b'HEADER'

out = sys.stdout.buffer
if sys.argv[1] == '--batch':
    for i in range(2, len(sys.argv), 4):
        frame = probe(sys.argv[i], sys.argv[i+1:i+4])
        out.write(b'%d\n' % len(frame) + frame)
else:
    out.write(probe(sys.argv[1], sys.argv[2:]))
"""


_LIMIT = WINDOW + GPU + HEADER + 256
_FORMAT_ERROR = '远程采样格式异常，请检查登录脚本或日志是否被截断。'
_SSH_ERROR = 'SSH 采样失败或超时，请检查主机信任、免密登录、python3 和日志路径。'


def _args(path, previous):
    import zlib
    if previous and previous.get('data'):
        return [path, str(previous['inode']), str(previous['size']), str(zlib.crc32(previous['data']))]
    return [path, '-1', '0', '0']


def _sample(alias, path, previous=None):
    return _request(alias, _args(path, previous), 1)


def _request(alias, items, count):
    args = ['python3', '-B', '-c', _PROBE, *items]
    limit = _LIMIT * count
    ssh = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/OpenSSH/ssh.exe'
    command = [str(ssh), '-nTxa', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes',
               '-oUpdateHostKeys=no', '-oClearAllForwardings=yes', '-oPermitLocalCommand=no',
               '-oConnectTimeout=5', alias, shlex.join(args)]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        timer = Timer(10, proc.kill)
        timer.start()
        try:
            response = proc.stdout.read(limit)
            if len(response) >= limit or (response and b'\n' not in response and response not in (b'ERR', b'HEADER')):
                proc.kill()
                raise ValueError
            if proc.wait():
                raise OSError
            return response
        finally:
            timer.cancel()


def _decode(raw, previous):
    if raw == b'ERR':
        return {'error': '远程日志读取失败，请检查文件路径和读取权限。'}
    if raw == b'HEADER':
        return {'error': '表头超过 8 KiB，无法识别列名。'}
    packet, body = raw.split(b'\n', 1)
    legacy = re.fullmatch(rb'X1( [0-9]{1,20}){4}', packet)
    if not legacy and not re.fullmatch(rb'X2( [0-9]{1,20}){6}', packet):
        raise ValueError
    inode, size, mtime, gpu_len, *extra = map(int, packet.split()[1:])
    offset = max(0, size - WINDOW)
    header_len, start = extra if extra else (0, offset)
    if (gpu_len > GPU or header_len > HEADER or mtime > 2**63 - 1
            or not offset <= start <= size or len(body) != gpu_len + header_len + size - start):
        raise ValueError
    data = body[gpu_len + header_len:]
    if start > offset:
        if not previous or inode != previous.get('inode') or start != previous.get('size'):
            raise ValueError
        data = previous['data'][-(start-offset):] + data
        if len(data) != size - offset:
            raise ValueError
    result = dict(gpu=body[:gpu_len].decode('utf-8', 'replace'), data=data,
                  inode=inode, size=size, mtime=mtime)
    if not legacy:
        result['header'] = decode_header(body[gpu_len:gpu_len+header_len])
    return result


def read_remote(alias, path, previous=None):
    try:
        validate_remote(alias, path)
    except ValueError as exc:
        return {'error': str(exc)}
    try:
        return _decode(_sample(alias, path, previous), previous)
    except ValueError:
        return {'error': _FORMAT_ERROR}
    except OSError:
        return {'error': _SSH_ERROR}


def _frames(packet, count):
    """Reject an incomplete batch rather than associating a frame with the wrong job."""
    pos = 0
    for _ in range(count):
        end = packet.index(b'\n', pos, pos + 6)
        if not packet[pos:end].isdigit():
            raise ValueError
        size = int(packet[pos:end])
        pos = end + 1
        if not 0 < size < _LIMIT or pos + size > len(packet):
            raise ValueError
        yield packet[pos:pos+size]
        pos += size
    if pos != len(packet):
        raise ValueError


def read_many(alias, sources):
    """One SSH invocation and one account GPU probe for up to four independent logs."""
    if not 1 <= len(sources) <= 4:
        raise ValueError('每次仅支持 1 至 4 份远程日志')
    results = [None] * len(sources)
    valid = []
    args = ['--batch']
    for i, (path, previous) in enumerate(sources):
        try:
            validate_remote(alias, path)
        except ValueError as exc:
            results[i] = {'error': str(exc)}
            continue
        valid.append(i)
        args.extend(_args(path, previous))
    if not valid:
        return results
    try:
        frames = list(_frames(_request(alias, args, len(valid)), len(valid)))
    except (OSError, ValueError) as exc:
        for i in valid:
            results[i] = {'error': _SSH_ERROR if isinstance(exc, OSError) else _FORMAT_ERROR}
        return results
    for i, frame in zip(valid, frames):
        try:
            results[i] = _decode(frame, sources[i][1])
        except ValueError:
            results[i] = {'error': _FORMAT_ERROR}
    return results
