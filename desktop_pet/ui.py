from tkinter import ttk, messagebox

BG = '#F5F6F1'
UI_FONT = 'Microsoft YaHei UI'
CARD = '#FFFEFA'
SOFT = '#F1F4EE'
BORDER = '#DDE5DA'
INK = '#2D3B36'
MUTED = '#627269'
ACCENT = '#4F7668'
HOVER = '#E6EEE6'


def draw_icon(canvas, x, y, name, size=18, color=ACCENT):
    """Draw small line icons with Canvas primitives, independent of fonts."""
    scale = size / 20
    def points(values):
        return [x + value * scale if index % 2 == 0 else y + value * scale
                for index, value in enumerate(values)]
    def line(values, **kw):
        return canvas.create_line(*points(values), fill=color, width=1.6,
                                  capstyle='round', joinstyle='round', **kw)
    def oval(values, **kw):
        return canvas.create_oval(*points(values), outline=color, width=1.6, **kw)
    if name == 'home':
        line([2, 9, 10, 2, 18, 9])
        line([4, 8, 4, 18, 8, 18, 8, 12, 12, 12, 12, 18, 16, 18, 16, 8])
    elif name == 'heart':
        line([10, 17, 3, 10, 2, 6, 5, 3, 8, 3, 10, 6,
              12, 3, 15, 3, 18, 6, 17, 10, 10, 17], smooth=True)
    elif name == 'clock':
        oval([3, 4, 17, 18])
        line([10, 7, 10, 11, 13, 13])
        line([8, 1, 12, 1])
    elif name == 'bolt':
        line([11, 1, 3, 11, 9, 11, 8, 19, 17, 8, 11, 8, 11, 1])
    elif name == 'chart':
        line([2, 2, 2, 18, 18, 18])
        for left, top in ((6, 10), (11, 5), (16, 8)):
            canvas.create_line(
                *points([left, 15, left, top]), fill=color, width=3, capstyle='round')
    elif name == 'settings':
        oval([4, 4, 16, 16])
        oval([8, 8, 12, 12])
        for values in ([10, 1, 10, 4], [10, 16, 10, 19], [1, 10, 4, 10],
                       [16, 10, 19, 10], [3, 3, 5, 5], [15, 15, 17, 17],
                       [3, 17, 5, 15], [15, 5, 17, 3]):
            line(values)
    elif name == 'bell':
        line([4, 14, 5, 11, 5, 7, 7, 3, 13, 3, 15, 7, 15, 11, 16, 14], smooth=True)
        line([3, 15, 17, 15])
        line([8, 18, 12, 18])
    elif name == 'check':
        line([3, 10, 8, 15, 17, 5])
    elif name == 'circle':
        oval([3, 3, 17, 17])
    elif name == 'chevron':
        line([7, 4, 13, 10, 7, 16])
    else:
        line([10, 1, 12, 8, 19, 10, 12, 12, 10, 19, 8, 12, 1, 10, 8, 8, 10, 1])


def style(root):
    s = ttk.Style(root)
    s.theme_use('clam')
    s.configure('.', font=(UI_FONT, 10), background=BG, foreground=INK)
    s.configure('TFrame', background=BG)
    s.configure('TLabel', background=BG)
    s.configure('Title.TLabel', font=('Microsoft YaHei UI', 20, 'bold'))
    s.configure('Muted.TLabel', foreground=MUTED)
    s.configure('TButton', padding=(12, 8), background='#E8EEE5', borderwidth=1,
                bordercolor=BORDER, focuscolor=ACCENT)
    s.map('TButton', background=[('disabled', '#EEF1EB'), ('active', HOVER)],
          foreground=[('disabled', '#929BAB')], bordercolor=[('focus', ACCENT)])
    s.configure('Accent.TButton', background=ACCENT, foreground='white')
    s.map('Accent.TButton', background=[('disabled', '#DDE5DA'), ('active', '#406555')],
          foreground=[('disabled', MUTED), ('!disabled', 'white')])
    s.configure('Treeview', rowheight=31, background='white', fieldbackground='white', borderwidth=0)
    s.configure('Treeview.Heading', padding=8, background='#E9EEE5')
    s.map('Treeview', background=[('selected', '#DEE9DD')],
          foreground=[('selected', INK)])
    s.configure('TNotebook', background=BG, borderwidth=0)
    s.configure('TNotebook.Tab', padding=(16, 9))
    s.map('TNotebook.Tab', background=[('selected', CARD)],
          foreground=[('selected', ACCENT)])
    s.configure('TEntry', padding=7, bordercolor=BORDER)
    s.map('TEntry', bordercolor=[('focus', ACCENT)])


def safe(parent, callback):
    try:
        callback()
    except Exception as exc:
        messagebox.showerror('操作未完成', str(exc), parent=parent)


def duration(seconds):
    minutes = int(seconds // 60)
    return f'{minutes // 60}小时{minutes % 60:02d}分' if minutes >= 60 else f'{minutes}分{int(seconds % 60):02d}秒'
