from PySide6.QtWidgets import QMessageBox


def safe(parent, callback):
    try:
        callback()
    except Exception as exc:
        QMessageBox.critical(parent, '操作未完成', str(exc))


def duration(seconds):
    minutes = int(seconds // 60)
    return f'{minutes // 60}小时{minutes % 60:02d}分' if minutes >= 60 else f'{minutes}分{int(seconds % 60):02d}秒'
