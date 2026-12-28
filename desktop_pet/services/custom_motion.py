"""User motion library. Only validated copies inside the local data folder are served."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import uuid

KEY = 'motion.custom'
MAX_BYTES = 32 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
ID = re.compile(r'custom_[0-9a-f]{32}')


def _read_clip(path):
    with path.open('rb') as stream:
        return stream.read(MAX_BYTES + 1)


def inspect_webp(path):
    from PIL import Image
    if not path.is_file() or path.suffix.lower() != '.webp':
        raise ValueError('请选择本机的 WebP 动画文件。')
    data = _read_clip(path)
    if len(data) > MAX_BYTES:
        raise ValueError('单个动作不能超过 32 MiB。')
    with Image.open(BytesIO(data), formats=['WEBP']) as clip:
        width, height = clip.size
        if not 2 <= clip.n_frames <= 600 or 'A' not in clip.getbands():
            raise ValueError('请选择含透明背景的多帧 WebP，帧数须为 2～600。')
        if not (64 <= width <= 1536 and 64 <= height <= 1536 and
                0.5 <= width / height <= 1.5 and width * height * clip.n_frames <= 160_000_000):
            raise ValueError('画幅不合适或解码量过大，建议使用 416 × 556 的角色动画。')
        duration = 0
        for i in range(clip.n_frames):
            clip.seek(i)
            clip.load()
            low, high = clip.getextrema()[-1]
            if low > 12 or high < 32:
                raise ValueError(f'第 {i+1} 帧缺少透明背景或可见角色。')
            delay = clip.info.get('duration', 0)
            if delay < 11:
                raise ValueError('帧间隔过短，每帧时长至少为 11 毫秒。')
            duration += delay
        if not 200 <= duration <= 15000:
            raise ValueError('动作时长须在 0.2～15 秒之间。')
        return data, dict(ms=duration, frames=clip.n_frames, size=len(data),
                          sha256=sha256(data).hexdigest(), width=width, height=height)


def preview_bytes(path, fingerprint=None):
    """Build a small, bounded hover clip once per card, off the GUI thread."""
    from PIL import Image
    if path.is_symlink() or path.resolve() != path:
        raise ValueError('动作路径不可用')
    data = _read_clip(path)
    if len(data) > MAX_BYTES or (fingerprint and sha256(data).hexdigest()[:32] != fingerprint):
        raise ValueError('动作副本已更改，请重新导入')
    with Image.open(BytesIO(data), formats=['WEBP']) as clip:
        frames, delays = [], []
        for i in range(clip.n_frames):
            clip.seek(i)
            clip.load()
            if not delays or delays[-1] >= 45:
                frame = clip.copy()
                frame.thumbnail((176, 208), Image.Resampling.BILINEAR)
                frames.append(frame)
                delays.append(0)
            delays[-1] += clip.info['duration']
        out = BytesIO()
        frames[0].save(out, 'WEBP', save_all=True, append_images=frames[1:],
                       duration=delays, loop=0, method=0, quality=82)
        cover = BytesIO()
        frames[len(frames)*2//5].save(cover, 'PNG')
        return out.getvalue(), cover.getvalue(), clip.width, clip.height, clip.n_frames


def verified_bytes(item):
    """Read a registered private copy; refuse replaced, missing or changed files."""
    path = Path(item['path'])
    if path.is_symlink() or not path.is_file():
        raise ValueError('动作文件不可用')
    data = _read_clip(path)
    if len(data) > MAX_BYTES or sha256(data).hexdigest() != item['sha256']:
        raise ValueError('动作文件已更改，请重新导入')
    return data


class CustomMotion:
    def __init__(self, app):
        self.app = app
        self.folder = Path(app.store.directory).resolve() / 'motions'
        self.items = {}
        self.job = None
        self.status = ''
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='motion-import')
        try:
            index = app.store.get(KEY, [])
        except ValueError:
            index = None
        if not isinstance(index, list):
            self.status = '动作索引无法读取，请检查本地数据。'
            return
        for item in index:
            if (isinstance(item, dict) and ID.fullmatch(str(item.get('id')))
                    and isinstance(item.get('name'), str)
                    and all(type(item.get(k)) is int for k in ('ms','frames','width','height','size'))
                    and 200 <= item['ms'] <= 15000 and 0 < item['size'] <= MAX_BYTES
                    and 2 <= item['frames'] <= 600 and 1 <= len(item['name']) <= 40
                    and isinstance(item.get('sha256'), str)
                    and re.fullmatch('[a-f0-9]{64}', item['sha256'])):
                self.items[item['id']] = {k: item[k] for k in (
                    'id', 'name', 'ms', 'frames', 'width', 'height', 'size', 'sha256')}
                if not (self.folder / (item['id'] + '.webp')).is_file():
                    self.status = '部分动作副本遗失，可移除后重新导入。'
            else:
                self.status = '部分动作索引损坏，请检查本地数据。'

    def _path(self, key):
        if self.folder.resolve() != self.folder or not ID.fullmatch(key):
            raise ValueError('动作目录或编号无效。')
        return self.folder / (key + '.webp')

    def clips(self):
        return {k: (v['name'], v['ms']) for k, v in self.items.items()}

    def snapshot(self):
        items = []
        for item in self.items.values():
            row = item.copy()
            row['fingerprint'] = row.pop('sha256')[:32]
            items.append(row)
        return {'items': items, 'busy': self.job is not None, 'status': self.status}

    def sync_renderer(self):
        host = getattr(self.app, 'renderer', None)
        if host and host.ready:
            try:
                registered = {k: dict(path=str(self._path(k)), ms=v['ms'], sha256=v['sha256'])
                              for k, v in self.items.items()}
            except (OSError, ValueError, RuntimeError):
                self.status = '动作目录不可用，请检查本地数据。'
                registered = {}
            host.state(custom_clips=registered)

    def _save(self, items):
        self.app.store.set(KEY, list(items.values()))
        self.items = items

    def execute(self, command, payload):
        if command == 'custom.import':
            raw = payload.get('path')
            if not isinstance(raw, str) or not Path(raw).is_absolute() or raw.startswith(('\\\\', '//')):
                raise ValueError('请从本机选择文件。')
            if self.job:
                raise ValueError('正在检查上一个动作，请稍候。')
            if len(self.items) >= 24:
                raise ValueError('最多保存 24 个自定义动作。')
            path = Path(raw)
            self.name = path.stem.strip()[:40] or '新动作'
            self.job = self.worker.submit(inspect_webp, path)
            self.status = '正在逐帧验证…'
            return self.status
        key = payload.get('id')
        if not isinstance(key, str) or key not in self.items:
            raise ValueError('动作已不存在。')
        if command == 'custom.play':
            if not self._path(key).is_file():
                raise ValueError('动作副本遗失，请删除后重新导入。')
            return self.app.play_custom(key)
        if command == 'custom.delete':
            target = self._path(key)
            if target.is_symlink():
                raise ValueError('动作副本不能为链接。')
            previous = self.items
            self._save({k: v for k, v in previous.items() if k != key})
            try:
                target.unlink(missing_ok=True)
            except OSError:
                self._save(previous)
                raise ValueError('无法移除本地副本，请稍后再试。') from None
            self.sync_renderer()
            if not self.job:
                self.status = '已移除动作副本，原文件保留。'
            return '已移除动作副本'
        raise ValueError('未知动作库指令')

    def tick(self, now):
        if self.job is None or not self.job.done():
            return
        job, self.job = self.job, None
        try:
            data, info = job.result()
            if any(v['sha256'] == info['sha256'] for v in self.items.values()):
                raise ValueError('此动作已经导入。')
            if any(v['name'] == self.name for v in self.items.values()):
                raise ValueError('已有同名动作，请重命名文件后导入。')
            if sum(v['size'] for v in self.items.values()) + len(data) > MAX_TOTAL:
                raise ValueError('动作库总量不能超过 256 MiB。')
            key = 'custom_' + uuid.uuid4().hex
            target = self._path(key)
            self.folder.mkdir(parents=True, exist_ok=True)
            # Start cleanup only after exclusive creation succeeds.
            output = target.open('xb')
            try:
                with output:
                    output.write(data)
                self._save({**self.items, key: dict(info, id=key, name=self.name)})
            except Exception:
                target.unlink(missing_ok=True)
                raise
            self.status = '已导入「' + self.name + '」'
            self.sync_renderer()
        except ValueError as exc:
            self.status = '导入失败，' + str(exc)
        except Exception:
            self.status = '导入失败，请检查文件能否正常解码和本地存储空间。'

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)
