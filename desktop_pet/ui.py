from tkinter import ttk, messagebox

BG = '#F5F6F1'
UI_FONT = 'Microsoft YaHei UI'
BORDER = '#DDE5DA'
INK = '#2D3B36'
MUTED = '#627269'
ACCENT = '#4F7668'
HOVER = '#E6EEE6'


def style(root):
    s = ttk.Style(root)
    s.theme_use('clam')
    s.configure('.', font=(UI_FONT, 10), background=BG, foreground=INK)
    s.configure('TFrame', background=BG)
    s.configure('TLabel', background=BG)
    s.configure('Muted.TLabel', foreground=MUTED)
    s.configure('TButton', padding=(12, 8), background='#E8EEE5', borderwidth=1,
                bordercolor=BORDER, focuscolor=ACCENT)
    s.map('TButton', background=[('disabled', '#EEF1EB'), ('active', HOVER)],
          foreground=[('disabled', '#929BAB')], bordercolor=[('focus', ACCENT)])
    s.configure('Accent.TButton', background=ACCENT, foreground='white')
    s.map('Accent.TButton', background=[('disabled', '#DDE5DA'), ('active', '#406555')],
          foreground=[('disabled', MUTED), ('!disabled', 'white')])


def safe(parent, callback):
    try:
        callback()
    except Exception as exc:
        messagebox.showerror('操作未完成', str(exc), parent=parent)


def duration(seconds):
    minutes = int(seconds // 60)
    return f'{minutes // 60}小时{minutes % 60:02d}分' if minutes >= 60 else f'{minutes}分{int(seconds % 60):02d}秒'
