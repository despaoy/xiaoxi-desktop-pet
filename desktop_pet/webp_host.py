"""Separate Qt renderer process; Tk retains all functional plugins."""
from pathlib import Path
import traceback

BASE = Path(__file__).resolve().parent.parent


def run(connection, position, disable_sandbox=False,
        size=(330, 345), visible=True):
    import os
    import sys
    from desktop_pet import windowing
    windowing.initialize()
    if disable_sandbox:
        # Chromium's renderer sandbox cannot initialize in some restricted or
        # remote sessions. Only opt in explicitly; pages are served locally.
        os.environ['QTWEBENGINE_DISABLE_SANDBOX'] = '1'
    sys.path.insert(0, str(BASE / '.runtime-live2d'))
    stage = 'imports'
    try:
        connection.send({'event': 'loading', 'stage': stage})
        import json
        import threading
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
        from PySide6.QtCore import QObject, QTimer, Qt, QUrl, Slot, Signal, QFile, QIODevice
        from PySide6.QtGui import QColor, QIcon, QCursor
        from PySide6.QtWidgets import QApplication
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebChannel import QWebChannel
        stage = 'application'
        connection.send({'event': 'loading', 'stage': stage})

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/qwebchannel.js':
                    script = QFile(':/qtwebchannel/qwebchannel.js')
                    if not script.open(QIODevice.OpenModeFlag.ReadOnly):
                        self.send_error(500)
                        return
                    body = bytes(script.readAll())
                    script.close()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/javascript')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                super().do_GET()

            def list_directory(self, path):
                self.send_error(403)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(
            ('127.0.0.1', 0),
            partial(Handler, directory=str(BASE / 'assets/character')))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stage = 'server'
        connection.send({'event': 'loading', 'stage': stage})
        app = QApplication([])
        app.setApplicationName('小汐桌宠')
        app.setApplicationDisplayName('小汐桌宠')
        app.setWindowIcon(QIcon(str(windowing.asset('app-icon.ico'))))
        app.setQuitOnLastWindowClosed(False)
        stage = 'webview'
        connection.send({'event': 'loading', 'stage': stage})
        window = QWebEngineView()
        class Page(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                connection.send({'event': 'console', 'level': int(getattr(level, 'value', level)),
                                 'message': message[:1000], 'source': source, 'line': line})
        window.setPage(Page(window))

        def page_loaded(ok):
            connection.send({'event': 'loaded', 'ok': bool(ok),
                             'url': window.url().toString()[:500]})

        def renderer_terminated(status, code):
            status_value = int(getattr(status, 'value', status))
            status_name = {0: '正常结束', 1: '异常终止', 2: '崩溃', 3: '被终止'}.get(
                status_value, f'状态 {status_value}')
            connection.send({'event': 'error', 'stage': 'chromium',
                             'message': f'Chromium 渲染进程{status_name}（status={status_value}, exit={code}）'})

        window.loadFinished.connect(page_loaded)
        window.page().renderProcessTerminated.connect(renderer_terminated)
        window.setWindowTitle('小汐 · 桌面伙伴')
        window.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                              Qt.WindowType.WindowStaysOnTopHint |
                              Qt.WindowType.Tool)
        window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        window.setStyleSheet('background: transparent')
        window.page().setBackgroundColor(QColor('transparent'))
        window.resize(int(size[0]), int(size[1]))
        def place(x, y, screen=None, *, dragging=False):
            from PySide6.QtCore import QPoint
            center = QPoint(x + window.width() // 2, y + window.height() // 2)
            target = screen or app.screenAt(center) or app.screenAt(QPoint(x, y)) or app.primaryScreen()
            if not target:
                return
            area = target.availableGeometry()
            nx, ny = windowing.clamp_to_work_area(x, y, window.width(), window.height(),
                (area.left(), area.top(), area.right() + 1, area.bottom() + 1))
            window.move(nx, ny)
            if not dragging and (nx, ny) != (x, y):
                connection.send({'event': 'moved', 'x': nx, 'y': ny})

        def recheck_screen(*_):
            place(window.x(), window.y())

        def track_screen(screen):
            screen.availableGeometryChanged.connect(recheck_screen)
            screen.geometryChanged.connect(recheck_screen)

        for screen in app.screens():
            track_screen(screen)
        app.screenAdded.connect(track_screen)
        app.screenRemoved.connect(lambda *_: QTimer.singleShot(0, recheck_screen))

        place(*position)
        window.setVisible(bool(visible))
        window.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        class Bridge(QObject):
            stateChanged = Signal(str)

            @Slot(str)
            def event(self, name):
                if name in ('ready', 'click', 'menu', 'hover', 'leave'):
                    connection.send({'event': name, 'x': window.x(), 'y': window.y(),
                                     'hwnd': int(window.winId())})

            @Slot(str)
            def error(self, message):
                connection.send({'event': 'error', 'stage': '页面脚本',
                                 'message': str(message)[:2000]})

            @Slot(str)
            def actionStarted(self, action):
                connection.send({'event':'action_started', 'action':action})

            @Slot()
            def beginDrag(self):
                self.origin = window.pos()
                if hasattr(self, 'grip'):
                    del self.grip
                connection.send({'event': 'drag_start'})

            @Slot(int, int)
            def drag(self, dx, dy):
                if hasattr(self, 'origin'):
                    # Chromium screen coordinates can change scale across monitors.
                    cursor = QCursor.pos()
                    if not hasattr(self, 'grip'):
                        from PySide6.QtCore import QPoint
                        self.grip = cursor - self.origin - QPoint(dx, dy)
                    point = cursor - self.grip
                    place(point.x(), point.y(), app.screenAt(cursor), dragging=True)

            @Slot()
            def endDrag(self):
                if hasattr(self, 'origin'):
                    del self.origin
                    if hasattr(self, "grip"):
                        del self.grip
                    connection.send({'event': 'moved', 'x': window.x(), 'y': window.y()})

        bridge = Bridge()
        channel = QWebChannel(window.page())
        channel.registerObject('pet', bridge)
        window.page().setWebChannel(channel)

        def poll():
            try:
                while connection.poll():
                    data = connection.recv()
                    if data.get('command') == 'close':
                        app.quit()
                        return
                    if data.get('command') == 'resize':
                        target = data.get('size') or (330, 345)
                        origin = data.get('position') or position
                        window.resize(int(target[0]), int(target[1]))
                        place(*origin)
                    if data.get('command') == 'state':
                        if 'visible' in data:
                            show = bool(data['visible'])
                            if show and not window.isVisible():
                                place(window.x(), window.y())
                            window.setVisible(show)
                            timer.setInterval(30 if show else 125)
                        bridge.stateChanged.emit(json.dumps(data))
            except (EOFError, OSError):
                app.quit()
        timer = QTimer()
        timer.timeout.connect(poll)
        timer.start(30 if visible else 125)
        stage = 'page'
        window.load(QUrl(f'http://127.0.0.1:{server.server_port}/idle.html'))
        if visible:
            window.show()
        stage = 'waiting-ready'
        connection.send({'event': 'loading', 'stage': stage})
        app.exec()
        server.shutdown()
    except Exception as exc:
        try:
            connection.send({'event': 'error', 'stage': stage, 'message': str(exc),
                             'traceback': traceback.format_exc()})
        except (OSError, EOFError):
            pass
    finally:
        connection.close()


class WebPHost:
    def __init__(self, position, disable_sandbox=False,
                 size=(330, 345), visible=True):
        import multiprocessing
        import time
        self.started = time.monotonic()
        self.disable_sandbox = bool(disable_sandbox)
        self.visible = bool(visible)
        self.size = tuple(int(value) for value in size)
        context = multiprocessing.get_context('spawn')
        self.connection, child = context.Pipe()
        self.process = context.Process(
            target=run, args=(child, position, self.disable_sandbox,
                              self.size, self.visible), daemon=True)
        self.process.start()
        child.close()
        self.ready = False

    def events(self):
        result = []
        try:
            while self.connection.poll():
                result.append(self.connection.recv())
        except (EOFError, OSError) as exc:
            result.append({'event': 'error', 'stage': '渲染通信', 'message': str(exc) or '动画进程连接中断'})
        return result

    def state(self, **values):
        if self.process.is_alive():
            try:
                self.connection.send({'command': 'state', **values})
            except (EOFError, OSError):
                pass

    def resize(self, size, position):
        self.size = tuple(int(value) for value in size)
        if self.process.is_alive():
            try:
                self.connection.send({'command': 'resize', 'size': self.size,
                                      'position': tuple(int(value) for value in position)})
            except (EOFError, OSError):
                pass

    def close(self):
        if self.process.is_alive():
            try:
                self.connection.send({'command': 'close'})
            except (EOFError, OSError):
                pass
            self.process.join(3)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(1)
        self.connection.close()
