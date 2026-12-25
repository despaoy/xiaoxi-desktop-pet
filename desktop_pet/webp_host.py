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
        from PySide6.QtCore import QEvent, QObject, QTimer, Qt, QUrl, Slot, Signal, QFile, QIODevice
        from PySide6.QtGui import QColor, QIcon, QCursor
        from PySide6.QtWidgets import QApplication
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebChannel import QWebChannel
        stage = 'application'
        connection.send({'event': 'loading', 'stage': stage})

        from desktop_pet.services.custom_motion import verified_bytes
        # Access only exact opaque identifiers registered by the parent. Never
        # mount the user data folder or pass source paths to the web page.
        custom_clips = {}

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith('/library/'):
                    item = custom_clips.get(self.path[9:])
                    if not item:
                        self.send_error(404)
                        return
                    try:
                        body = verified_bytes(item)
                    except (OSError, ValueError):
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/webp')
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                    self.end_headers()
                    self.wfile.write(body)
                    return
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
        quitting = False

        def shutdown():
            nonlocal quitting
            quitting = True
            app.quit()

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
            if quitting and status_value == 0 and code == 0:
                return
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
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        window.setStyleSheet('background: transparent')
        window.page().setBackgroundColor(QColor('transparent'))
        window.resize(int(size[0]), int(size[1]))
        def pet_area(screen, w, h):
            a = screen.availableGeometry()
            return windowing.pet_work_area(w, h, (a.left(), a.top(), a.right()+1, a.bottom()+1))

        def place(x, y, screen=None, *, dragging=False):
            from PySide6.QtCore import QPoint
            center = QPoint(x + window.width() // 2, y + window.height() // 2)
            target = screen or app.screenAt(center) or app.screenAt(QPoint(x, y)) or app.primaryScreen()
            if not target:
                return
            area = pet_area(target, window.width(), window.height())
            nx, ny = windowing.clamp_to_work_area(x, y, window.width(), window.height(), area)
            window.move(nx, ny)
            if not dragging and (nx, ny) != (x, y):
                connection.send({'event': 'moved', 'x': nx, 'y': ny})

        def recheck_screen(*_):
            motion.slide.stop()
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

            def eventFilter(self, obj, event):
                # WebEngine may consume Ctrl+wheel before the page receives it.
                if (event.type() == QEvent.Type.Wheel
                        and event.modifiers() & Qt.KeyboardModifier.ControlModifier
                        and (obj is window or obj is window.focusProxy())):
                    delta = event.angleDelta().y() or event.pixelDelta().y()
                    if delta:
                        self.stateChanged.emit(json.dumps({'wheel': delta, 'at': event.timestamp()}))
                    event.accept()
                    return True
                return False

            @Slot(str)
            def event(self, name):
                if name == 'ready':
                    connection.send({'event': name, 'x': window.x(), 'y': window.y(),
                                     'hwnd': int(window.winId())})
                elif name in ('press', 'click', 'menu', 'hover', 'leave', 'dismiss',
                              'workbench', 'nod', 'grow', 'shrink'):
                    connection.send({'event': name})

            @Slot(str)
            def error(self, message):
                connection.send({'event': 'error', 'stage': '页面脚本',
                                 'message': str(message)[:2000]})

            @Slot(str)
            def actionStarted(self, action):
                connection.send({'event':'action_started', 'action':action})

            @Slot()
            def beginDrag(self):
                motion.slide.stop()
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
                    motion.release(app.screenAt(QCursor.pos()) or window.screen())

        def report_position():
            connection.send({'event': 'moved', 'x': window.x(), 'y': window.y()})

        def sync_page(show):
            if show:
                place(window.x(), window.y())
            bridge.stateChanged.emit(json.dumps({'visible': show}))
            timer.setInterval(30 if show else 125)

        from desktop_pet.window_motion import WindowMotion
        from desktop_pet.hit_test import CursorHitTest
        motion = WindowMotion(window, visible, sync_page, report_position)
        hit_test = CursorHitTest(window)
        bridge = Bridge()
        app.installEventFilter(bridge)
        channel = QWebChannel(window.page())
        channel.registerObject('pet', bridge)
        window.page().setWebChannel(channel)

        def poll():
            nonlocal custom_clips
            try:
                while connection.poll():
                    data = connection.recv()
                    if data.get('command') == 'close':
                        shutdown()
                        return
                    if data.get('command') == 'resize':
                        motion.slide.stop()
                        target = data.get('size') or (330, 345)
                        origin = data.get('position') or position
                        screen = window.screen()
                        x, y = origin
                        if screen and tuple(target) != (window.width(), window.height()):
                            old = pet_area(screen, window.width(), window.height())
                            new = pet_area(screen, *target)
                            if window.x() == old[0]:
                                x = new[0]
                            elif window.x() + window.width() == old[2]:
                                x = new[2] - target[0]
                            if window.y() == old[1]:
                                y = new[1]
                            elif window.y() + window.height() == old[3]:
                                y = new[3] - target[1]
                        window.resize(int(target[0]), int(target[1]))
                        place(x, y, screen)
                        if (x, y) != tuple(origin):
                            report_position()
                    if data.get('command') == 'state':
                        if 'passthrough' in data:
                            hit_test.set_enabled(bool(data.pop('passthrough')))
                        if 'custom_clips' in data:
                            custom_clips = data.pop('custom_clips')
                            data['library'] = {k: v['ms'] for k, v in custom_clips.items()}
                        motion.update(data)
                        if data.pop('recall', False):
                            motion.slide.stop()
                            screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
                            if screen:
                                _, _, right, bottom = pet_area(screen, window.width(), window.height())
                                x = right - window.width() - 28
                                y = bottom - window.height() - 20
                                place(x, y, screen)
                                connection.send({'event': 'moved', 'x': window.x(), 'y': window.y()})
                        if not motion.visible:
                            data.pop('clip', None)
                        data.pop('command', None)
                        if data:
                            bridge.stateChanged.emit(json.dumps(data))
            except (EOFError, OSError):
                shutdown()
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
        context = multiprocessing.get_context('spawn')
        self.connection, child = context.Pipe()
        self.process = context.Process(
            target=run, args=(child, position, bool(disable_sandbox),
                              tuple(map(int, size)), bool(visible)), daemon=True)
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

    def _send(self, command, **values):
        if self.process.is_alive():
            try:
                self.connection.send({'command': command, **values})
            except (EOFError, OSError):
                # events() owns disconnection reporting.
                pass

    def state(self, **values):
        self._send('state', **values)

    def resize(self, size, position):
        self._send('resize', size=tuple(map(int, size)), position=tuple(map(int, position)))

    def close(self):
        self._send('close')
        if self.process.is_alive():
            self.process.join(3)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(1)
        self.connection.close()
