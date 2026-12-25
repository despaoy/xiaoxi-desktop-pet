"""Read-only SSH probe. Only explicit local Host aliases, never raw credentials."""
import os
from pathlib import Path
import re
import shlex
import subprocess
from threading import Timer


def validate_remote(alias, path):
    if not isinstance(alias, str) or not re.fullmatch(r'[a-zA-Z0-9][\w.-]{0,62}', alias, re.ASCII):
        raise ValueError('请输入 SSH 配置中的主机别名')
    if (not isinstance(path, str) or len(path) > 1024 or '..' in path.split('/')
            or not re.fullmatch(r'/(?:[\w.-]+/)*[\w.-]+\.(?:log|txt|out|jsonl)', path, re.I)):
        raise ValueError('请输入 Linux 日志绝对路径，仅支持 .log、.txt、.out、.jsonl')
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
_PROBE = """
import os, stat, subprocess, sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NONBLOCK)
s = os.fstat(fd)
if not stat.S_ISREG(s.st_mode):
    sys.exit(2)
os.lseek(fd, max(0, s.st_size - 65536), 0)
data = os.read(fd, min(65536, s.st_size))
os.close(fd)
gpu = b''
try:
    gpu = subprocess.check_output(['nvidia-smi',
        '--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu',
        '--format=csv,noheader,nounits'], timeout=3)[:8192]
except (OSError, subprocess.SubprocessError):
    pass
print('X1', s.st_ino, s.st_size, s.st_mtime_ns, len(gpu), flush=True)
sys.stdout.buffer.write(gpu + data)
"""


def _sample(alias, path):
    ssh = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/OpenSSH/ssh.exe'
    command = [str(ssh), '-nTxa', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes',
               '-oUpdateHostKeys=no', '-oClearAllForwardings=yes', '-oPermitLocalCommand=no',
               '-oConnectTimeout=5', alias, shlex.join(['python3', '-c', _PROBE, path])]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        timer = Timer(10, proc.kill)
        timer.start()
        try:
            response = proc.stdout.read(75000)
            if len(response) >= 75000:
                proc.kill()
                raise ValueError
            if proc.wait():
                raise OSError
            return response
        finally:
            timer.cancel()


def read_remote(alias, path):
    try:
        validate_remote(alias, path)
    except ValueError as exc:
        return {'error': str(exc)}
    try:
        header, body = _sample(alias, path).split(b'\n', 1)
        if not re.fullmatch(rb'X1( [0-9]{1,20}){4}', header):
            raise ValueError
        inode, size, mtime, offset = map(int, header.split()[1:])
        if offset > 8192 or len(body) != offset + min(size, 65536) or mtime > 2**63 - 1:
            raise ValueError
        return dict(gpu=body[:offset].decode('utf-8', 'replace'), data=body[offset:],
                    inode=inode, size=size, mtime=mtime)
    except ValueError:
        return {'error': '远程采样格式异常，请检查登录脚本或日志是否被截断。'}
    except OSError:
        return {'error': 'SSH 采样失败或超时，请检查主机信任、免密登录、python3 和日志路径。'}
