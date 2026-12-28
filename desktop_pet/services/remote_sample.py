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
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NONBLOCK)
s = os.fstat(fd)
if not stat.S_ISREG(s.st_mode):
    sys.exit(2)
start = max(0, s.st_size - 65536)
header = b''
table = sys.argv[1].lower().endswith(('.csv', '.tsv'))
if table or (start and sys.argv[1].lower().endswith(('.log', '.txt', '.out'))):
    first = os.read(fd, min(s.st_size, 8193)).split(b'\n', 1)[0]
    if table and len(first) > 8192:
        sys.exit(3)
    if table or (len(first) <= 8192 and any(d in first for d in (b',', b';', b'\t'))):
        header = first
os.lseek(fd, start, 0)
data = os.read(fd, s.st_size - start)
if len(data) != s.st_size - start:
    sys.exit(4)
if len(sys.argv) == 5:
    inode, size, checksum = map(int, sys.argv[2:])
    if s.st_ino == inode and start < size <= s.st_size:
        # The client knows the last 256 bytes at its committed boundary.
        n = size - start
        if n >= min(256, size) and zlib.crc32(data[max(0,n-256):n]) == checksum:
            data = data[n:]
            start = size
os.close(fd)
gpu = b''
try:
    gpu = subprocess.check_output(['nvidia-smi',
        '--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu',
        '--format=csv,noheader,nounits'], timeout=3)[:8192]
except (OSError, subprocess.SubprocessError):
    pass
print('X2', s.st_ino, s.st_size, s.st_mtime_ns, len(gpu), len(header), start, flush=True)
sys.stdout.buffer.write(gpu + header + data)
"""


def _sample(alias, path, previous=None):
    import zlib
    args = ['python3', '-c', _PROBE, path]
    if previous and previous.get('data'):
        args.extend(map(str, (previous['inode'], previous['size'], zlib.crc32(previous['data'][-256:]))))
    limit = WINDOW + GPU + HEADER + 256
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
            if len(response) >= limit or (response and b'\n' not in response):
                proc.kill()
                raise ValueError
            if proc.wait():
                raise OSError
            return response
        finally:
            timer.cancel()


def read_remote(alias, path, previous=None):
    try:
        validate_remote(alias, path)
    except ValueError as exc:
        return {'error': str(exc)}
    try:
        packet, body = _sample(alias, path, previous).split(b'\n', 1)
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
    except ValueError:
        return {'error': '远程采样格式异常，请检查登录脚本或日志是否被截断。'}
    except OSError:
        return {'error': 'SSH 采样失败或超时，请检查主机信任、免密登录、python3 和日志路径。'}
