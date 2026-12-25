"""Compact icon-and-text menu with stable adaptive shortcuts and complete flyouts.

Plain Tk, local usage only. The home remains the single full-feature dashboard.
"""
from functools import lru_cache
import math
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path
try:
    from PIL import Image, ImageTk
except ImportError:  # Basic Tk mode remains standard-library-only.
    Image = ImageTk = None
from desktop_pet.action_usage import recommended_actions
from desktop_pet.actions import CATEGORIES
from desktop_pet.graphics import rounded_rect
from desktop_pet.menu_pointer import PopupClicks
from desktop_pet.menu_style import display_scale, layout_width, shortcut_presentation, wrap_label
from desktop_pet.theme import DARK, LIGHT
from desktop_pet.ui import UI_FONT
from desktop_pet.windowing import native_window_bounds


def menu_palette():
    # Read the Hub's native QSettings value on open without loading Qt into Tk.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\XiaoXi\Hub') as key:
            dark, _ = winreg.QueryValueEx(key, 'dark')
        return DARK if str(dark).lower() in ('true', '1') else LIGHT
    except (ImportError, OSError):
        return LIGHT


BASE = Path(__file__).resolve().parent.parent
KEY = '#FE00FE'

SUB_WIDTH = 178

CATEGORY_ICONS = {
    'companion': 'heart', 'productivity': 'bell', 'shortcuts': 'folder',
    'usage': 'chart', 'settings': 'settings',
}


def menu_fonts(root):
    scale = display_scale(root.winfo_fpixels('1i'))
    families = set(tkfont.families(root))
    family = next((name for name in (UI_FONT, 'Microsoft YaHei', 'Noto Sans CJK SC',
                                     'Noto Sans CJK JP') if name in families), UI_FONT)
    # Negative sizes are pixels: Tk must not apply point scaling a second time.
    return scale, family


@lru_cache(maxsize=4)
def _portrait(size):
    with Image.open(BASE / 'assets/ui/menu-portrait-lavender.png') as source:
        return source.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)


def menu_metrics(root, scale, family, actions):
    font = tkfont.Font(root, family=family, size=-round(13 * scale))
    quick_font = tkfont.Font(root, family=family, size=-round(12 * scale))
    labels = [shortcut_presentation(a.id, a.title)[0] for a in actions]
    width = layout_width(quick_font.measure, labels,
                         [title for title, _ in CATEGORIES.values()], scale,
                         root.winfo_screenwidth())
    width = max(width, min(root.winfo_screenwidth() - 16,
                max(font.measure(title) for title, _ in CATEGORIES.values()) + round(76 * scale)))
    return width, max(round(28 * scale), font.metrics('linespace') + round(8 * scale))


def clamp_position(x, y, width, height, screen_w, screen_h):
    return (max(0, min(int(x), max(0, screen_w - width - 8))),
            max(0, min(int(y), max(0, screen_h - height - 8))))


def avoid_rectangles(x, y, width, height, screen_w, screen_h, obstacles):
    """Keep a popup on screen, preferring the nearest unobstructed position."""
    candidates = [(x, y)]
    for left, top, right, bottom in obstacles:
        candidates.extend(((right + 12, y), (left - width - 12, y),
                           (x, top - height - 12), (x, bottom + 12)))
    def score(point):
        px, py = point
        overlap = sum(max(0, min(px + width, r) - max(px, l)) *
                      max(0, min(py + height, b) - max(py, t))
                      for l, t, r, b in obstacles)
        return overlap, (px - x)**2 + (py - y)**2
    return min((clamp_position(a, b, width, height, screen_w, screen_h)
                for a, b in candidates), key=score)


def popup_anchor(app):
    # Qt positions/sizes are device-independent; never compare them directly
    # with DPI-aware Tk coordinates. Query the live HWND on every menu opening.
    actual = native_window_bounds(getattr(app, 'renderer_window_id', None))
    if actual is not None:
        return actual
    x, y = getattr(app, 'pet_x', 0), getattr(app, 'pet_y', 0)
    w, h = getattr(app, 'pet_width', 0), getattr(app, 'pet_height', 0)
    return (x, y, x + w, y + h), (0, 0, app.root.winfo_screenwidth(), app.root.winfo_screenheight())


def draw_menu_icon(canvas, x, y, name, size=18, color=LIGHT.accent):
    """Consistent line artwork, never dependent on emoji/icon-font availability."""
    unit = size / 20
    def coords(values):
        return [x + n*unit if j%2 == 0 else y+n*unit for j,n in enumerate(values)]
    def line(values, **kwargs):
        canvas.create_line(*coords(values), fill=color, width=max(1.4, size/11),
                           capstyle='round', joinstyle='round', **kwargs)
    def oval(values):
        canvas.create_oval(*coords(values), outline=color, width=max(1.4, size/11))
    if name == 'folder':
        line([2,5,2,17,18,17,18,7,10,7,8,4,2,4,2,5])
    elif name == 'speaker':
        line([2,8,6,8,11,4,11,17,6,13,2,13,2,8])
        line([14,7,16,10,14,14], smooth=True)
        line([17,4,20,10,17,17], smooth=True)
    elif name in ('eye','eye_off'):
        line([1,10,5,5,10,4,15,5,19,10,15,15,10,16,5,15,1,10], smooth=True)
        oval([7,7,13,13])
        if name == 'eye_off':
            line([2,2,18,18])
    elif name == 'power':
        canvas.create_arc(*coords([3,3,17,18]), start=130, extent=280, style='arc',
                          outline=color, width=max(1.4,size/11))
        line([10,1,10,10])
    elif name == 'moon':
        line([13,2,6,3,2,8,3,14,8,18,14,17,18,12,12,13,8,9,9,4,13,2], smooth=True)
    elif name == 'wave':
        line([4,10,3,7,4,6,8,10,5,4,6,3,10,8,9,2,11,2,13,8,14,4,16,5,16,13,
              14,17,10,19,6,17,2,12,3,11,6,13], smooth=True)
        line([16,1,18,2,19,5], smooth=True)
    elif name == 'nod':
        oval([2,2,18,18])
        line([5,9,7,10,8,9])
        line([12,9,13,10,15,9])
        line([7,12,10,15,13,12], smooth=True)
    elif name == 'think':
        line([5,13,1,11,1,6,4,3,10,2,16,3,19,6,19,10,16,13,11,14,8,14,4,18,5,13], smooth=True)
        for dot in (6,10,14):
            line([dot,7.7,dot,8.3])
    elif name == 'heart':
        line([10,17,3,10,2,6,5,3,8,3,10,6,12,3,15,3,18,6,17,10,10,17], smooth=True)
    elif name == 'clock':
        oval([3,3,17,17])
        line([10,6,10,10,14,12])
    elif name == 'chart':
        line([3,17,3,11,6,11,6,17,3,17])
        line([9,17,9,3,12,3,12,17,9,17])
        line([15,17,15,7,18,7,18,17,15,17])
    elif name == 'settings':
        oval([5,5,15,15])
        oval([8,8,12,12])
        for values in ([10,1,10,4],[10,16,10,19],[1,10,4,10],[16,10,19,10],
                       [3,3,5,5],[15,15,17,17],[3,17,5,15],[15,5,17,3]):
            line(values)
    elif name == 'bell':
        line([4,14,5,11,5,7,7,3,13,3,15,7,15,11,16,14],smooth=True)
        line([3,15,17,15])
        line([8,18,12,18])
    elif name == 'check':
        line([3,10,8,15,17,5])
    elif name == 'home':
        line([2,9,10,2,18,9])
        line([4,8,4,18,8,18,8,12,12,12,12,18,16,18,16,8])
    else:
        line([10,1,12,8,19,10,12,12,10,19,8,12,1,10,8,8,10,1])


def arrow_navigation(window, rows):
    def move(step):
        options = [r for r in rows if r.enabled]
        if options:
            current = window.focus_get()
            index = options.index(current) if current in options else (-1 if step > 0 else 0)
            options[(index + step) % len(options)].focus_set()
        return 'break'
    window.bind('<Down>', lambda _: move(1))
    window.bind('<Up>', lambda _: move(-1))


class MenuHomeButton(tk.Canvas):
    def __init__(self, parent, menu, page='home'):
        self.palette = menu.palette
        self.page = page
        self.title = '小屋' if page == 'home' else '工作台'
        self.menu, self.hover = menu, False
        self.font = tkfont.Font(parent,family=menu.font_family,size=-round(12*menu.scale))
        self.w = self.font.measure(self.title)+round(34*menu.scale)
        self.h = max(round(28*menu.scale),self.font.metrics('linespace')+round(8*menu.scale))
        super().__init__(parent,width=self.w,height=self.h,bg=self.palette.card,
                         highlightthickness=0,takefocus=True,cursor='hand2')
        for event in ('<Button-1>','<Return>','<space>'):
            self.bind(event, self._activate)
        for event in ('<Enter>','<FocusIn>'):
            self.bind(event,lambda e:self._hover(True))
        for event in ('<Leave>','<FocusOut>'):
            self.bind(event,lambda e:self._hover(False))
        self._draw()

    def _activate(self,event=None):
        self.menu._open_home(self.page)
        return 'break'

    def _hover(self,value):
        self.hover=value
        self._draw()

    def _draw(self):
        self.delete('all')
        scale=self.menu.scale
        rounded_rect(self,0,0,self.w-1,self.h-1,round(7*scale),self.palette.line)
        rounded_rect(self,1,1,self.w-2,self.h-2,round(7*scale),self.palette.hover if self.hover else self.palette.soft)
        size=round(17*scale)
        draw_menu_icon(self,round(7*scale),(self.h-size)/2,'home' if self.page=='home' else 'chart',size,self.palette.accent)
        self.create_text(round(28*scale),self.h/2,text=self.title,anchor='w',font=self.font,fill=self.palette.accent)


def clock_text(seconds):
    seconds = max(0, math.ceil(seconds))
    if seconds >= 3600:
        return f'{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}'
    return f'{seconds // 60}:{seconds % 60:02d}'


class MenuTimer(tk.Frame):
    """A timer strip bound to the round that was open when the menu appeared."""
    def __init__(self, parent, menu, service):
        self.palette = menu.palette
        super().__init__(parent, bg=self.palette.card)
        self.menu, self.service = menu, service
        self.revision = service.revision
        self.job = None
        px = lambda n: round(n * menu.scale)
        font = (menu.font_family, -px(12), 'bold')
        self.caption = tk.Label(self, bg=self.palette.card, fg=self.palette.ink, font=font, anchor='w')
        self.caption.pack(side='left', fill='x', expand=True)
        self.controls = {}
        for delta in (5, -5):
            btn = tk.Button(self, text=f'{delta:+} 分', font=(menu.font_family, -px(12)),
                            bg=self.palette.hover, fg=self.palette.accent, disabledforeground=self.palette.muted,
                            activebackground=self.palette.accent, activeforeground=self.palette.card,
                            relief='flat', bd=0, padx=px(7), pady=px(4), cursor='hand2',
                            command=lambda d=delta: self.adjust(d))
            btn.pack(side='right', padx=px(2))
            btn.bind('<Return>', lambda e, b=btn: b.invoke())
            self.controls[delta] = btn
        self.bind('<Enter>', lambda e: menu.close_submenu())
        self.refresh()

    def refresh(self):
        self.job = None
        timer = self.service.current
        if not timer or self.service.revision != self.revision:
            self.error('计时已变化，请重新打开菜单')
            return
        seconds = timer['remaining'] if timer.get('paused') else (
            datetime.fromisoformat(timer['due']) - datetime.now()).total_seconds()
        state = '暂停' if timer.get('paused') else '剩余'
        self.caption.configure(text=f"{timer['kind']}{state}  {clock_text(seconds)}")
        for delta, button in self.controls.items():
            allowed = seconds > 0 and seconds + delta * 60 > 0 and timer['minutes'] + delta <= 240
            button.configure(state='normal' if allowed else 'disabled')
        self.job = self.after(1000, self.refresh)

    def adjust(self, delta):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        try:
            self.service.adjust(delta, expected_revision=self.revision)
        except ValueError as exc:
            self.error(str(exc))
            return
        except Exception:
            import logging
            logging.exception('Menu timer adjustment failed')
            self.error('计时保存失败，请检查日志')
            return
        self.revision = self.service.revision
        self.refresh()

    def error(self, text):
        for button in self.controls.values():
            button.pack_forget()
        self.caption.configure(text=text, fg=self.palette.danger, wraplength=self.menu.card_width - 2*self.menu.inset - 10)

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()


class Card(tk.Toplevel):
    def __init__(self, app, width, *, inset, radius, palette):
        self.palette = palette
        super().__init__(app.root)
        self.app = app
        self.card_width = width
        self.inset = inset
        self.radius = radius
        self.animation_jobs = []
        self._card_destroyed = False
        self.withdraw()
        self.overrideredirect(True)
        self.attributes('-topmost', True)
        self.configure(bg=KEY)
        try:
            self.attributes('-transparentcolor', KEY)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill='both', expand=True)
        self.body = tk.Frame(self.canvas, bg=self.palette.card)

    def finish(self, x, y, focus=True):
        self.body.update_idletasks()
        width = self.card_width
        height = max(56, self.body.winfo_reqheight() + 2 * self.inset)
        self.canvas.configure(width=width, height=height)
        rounded_rect(self.canvas, 0, 0, width, height, self.radius + 1, self.palette.line)
        rounded_rect(self.canvas, 1, 1, width - 1, height - 1, self.radius, self.palette.card)
        self.canvas.create_window(self.inset, self.inset, window=self.body, anchor='nw',
                                  width=width - 2 * self.inset, height=height - 2 * self.inset)
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        left, top, right, bottom = getattr(self, 'placement_area', (0, 0, screen_w, screen_h))
        obstacles = getattr(self, 'placement_obstacles', ())
        x, y = avoid_rectangles(x - left, y - top, width, height, right - left, bottom - top,
            [(l - left, t - top, r - left, b - top) for l, t, r, b in obstacles])
        x, y = x + left, y + top
        # +negative is an absolute coordinate in Tk; -negative is edge-relative.
        self.geometry(f'{width}x{height}+{x}+{y}')
        self._set_alpha(0.0)
        self.deiconify()
        if getattr(self.app, 'store', {}).get('pet.smooth', True):
            for delay, opacity in ((8, .55), (24, .83), (42, .96), (64, 1.0)):
                self.animation_jobs.append(self.after(delay, self._set_alpha, opacity))
        else:
            self._set_alpha(1.0)
        if focus:
            self.focus_force()
        return height

    def destroy(self):
        if self._card_destroyed:
            return
        self._card_destroyed = True
        for job in self.animation_jobs:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self.animation_jobs.clear()
        super().destroy()

    def _set_alpha(self, value):
        try:
            if self.winfo_exists():
                self.attributes('-alpha', value)
        except tk.TclError:
            pass


class Row(tk.Frame):
    def __init__(self, parent, menu, icon, label, hint='', chevron=False,
                 command=None, category=None, enabled=True, danger=False,
                 height=28, font_size=9, in_submenu=False):
        self.palette = menu.palette
        super().__init__(parent, bg=self.palette.card, height=height, takefocus=enabled, highlightthickness=0)
        self.scale = getattr(menu, 'scale', 1.0)
        px = lambda value: max(1, round(value * self.scale))
        font_size = -px(13)
        font_family = getattr(menu, 'font_family', UI_FONT)
        self.pack_propagate(False)
        self.menu = menu
        self.category = category
        self.command = command
        self.enabled = enabled
        self.danger = danger
        self.in_submenu = in_submenu
        self._base_icon = self.palette.danger if danger else self.palette.accent
        self._base_text = self.palette.danger if danger else self.palette.ink
        self._hover_bg = self.palette.warning if danger else self.palette.hover
        self._parts = [self]
        self.icon = None
        self.icon_name = icon
        if icon:
            self.icon = tk.Canvas(self, width=px(24), height=px(24), bg=self.palette.card, highlightthickness=0)
            draw_menu_icon(self.icon, px(3), px(3), icon, size=px(18), color=self._base_icon if enabled else self.palette.disabled)
            self.icon.pack(side='left', padx=(px(6), px(6)))
            self._parts.append(self.icon)
        else:
            spacer = tk.Frame(self, bg=self.palette.card, width=24, height=1)
            spacer.pack(side='left')
            self._parts.append(spacer)
        self.text = tk.Label(self, text=label, font=(font_family, font_size), bg=self.palette.card,
                             fg=self._base_text, anchor='w')
        self.hint = None
        if hint:
            self.hint = tk.Label(self, text=hint, font=(UI_FONT, 7), bg=self.palette.card, fg=self.palette.muted)
            self.hint.pack(side='right', padx=(2, 6))
            self._parts.append(self.hint)
        self.chevron = None
        if chevron:
            self.chevron = tk.Label(self, text='›', font=(font_family, -px(18)),
                                    bg=self.palette.card, fg=self.palette.muted)
            self.chevron.pack(side='right', padx=(0, 6))
            self._parts.append(self.chevron)
        self.text.pack(side='left', fill='x', expand=True)
        cursor = 'hand2' if enabled else 'arrow'
        for widget in self._parts + [self.text]:
            widget.configure(cursor=cursor)
            if enabled:
                widget.bind('<Enter>', self._enter)
                widget.bind('<Leave>', self._leave)
                widget.bind('<Button-1>', self._click)
        self.bind('<Return>', self._click)
        self.bind('<space>', self._click)
        self.bind('<FocusIn>', self._enter)
        self.bind('<FocusOut>', self._leave)
        if category:
            self.bind('<Right>', self._click)
        if not enabled:
            self.text.configure(fg=self.palette.disabled)

    def _enter(self, event=None):
        self.set_hover(True)
        if self.category:
            self.menu.schedule_submenu(self)
        elif not self.in_submenu:
            self.menu.close_submenu()

    def _leave(self, event=None):
        self.set_hover(False)

    def _click(self, event=None):
        if not self.enabled:
            return None
        if self.category:
            self.menu.open_submenu(self)
            if getattr(event, 'keysym', '') in ('Right', 'Return', 'space'):
                rows = self.menu.flyout.action_rows
                first = next((row for row in rows if row.enabled), None)
                if first is not None:
                    first.focus_set()
        elif self.command:
            self.menu.close()
            self.command()
        return 'break'

    def set_hover(self, on):
        if not self.enabled:
            return
        bg = self._hover_bg if on else self.palette.card
        fg = (self.palette.danger if self.danger else self.palette.accent) if on else self._base_text
        icon_fg = (self.palette.danger if self.danger else self.palette.accent) if on else self._base_icon
        for widget in self._parts + [self.text]:
            widget.configure(bg=bg)
        self.text.configure(fg=fg)
        if self.icon:
            self.icon.delete('all')
            draw_menu_icon(self.icon, round(3*self.scale), round(3*self.scale), self.icon_name, size=round(18*self.scale), color=icon_fg)
        if self.chevron:
            self.chevron.configure(fg=self.palette.accent if on else self.palette.muted)


class QuickButton(tk.Canvas):
    """A measured icon+label tile; no shortened-to-ellipsis action names."""
    def __init__(self, parent, menu, action):
        self.palette = menu.palette
        self.menu, self.action = menu, action
        self.title = str(action.title)
        self.label, self.icon_name = shortcut_presentation(action.id, self.title)
        self.hover, self.tip, self.tip_job = False, None, None
        self.scale = menu.scale
        self.font = tkfont.Font(parent, family=menu.font_family, size=-round(12*self.scale))
        self.cell_width = (menu.card_width - round(34*self.scale)) // 3
        self.lines = wrap_label(self.label, self.font.measure,
                               max(1, self.cell_width - round(28*self.scale)))
        height = max(round(28*self.scale), len(self.lines)*self.font.metrics('linespace')+round(8*self.scale))
        super().__init__(parent, bg=self.palette.card, width=self.cell_width, height=height,
                         highlightthickness=0, takefocus=True, cursor='hand2')
        self.bind('<Configure>', self._draw)
        self.bind('<Enter>', self._enter)
        self.bind('<Leave>', self._leave)
        self.bind('<FocusIn>', self._enter)
        self.bind('<FocusOut>', self._leave)
        self.bind('<Button-1>', self._activate)
        self.bind('<Return>', self._activate)
        self.bind('<space>', self._activate)

    def _draw(self, event=None):
        self.delete('all')
        w, h = max(1, self.winfo_width()), self.winfo_height()
        r = round(7*self.scale)
        rounded_rect(self, 0, 0, w-1, h-1, r, self.palette.line)
        rounded_rect(self, 1, 1, w-2, h-2, r, self.palette.hover if self.hover else self.palette.soft)
        size, gap = round(16*self.scale), round(4*self.scale)
        text_width = max(self.font.measure(line) for line in self.lines)
        left = (w-size-gap-text_width)/2
        draw_menu_icon(self, left, (h-size)/2, self.icon_name, size, self.palette.accent)
        self.create_text(left+size+gap, h/2, text='\n'.join(self.lines), anchor='w',
                         font=self.font, fill=self.palette.ink, justify='center')

    def _enter(self, event=None):
        self.hover = True
        self.menu.close_submenu()
        self._draw()
        self._cancel_tip()
        self.tip_job = self.after(450, self._show_tip)

    def _show_tip(self):
        self.tip_job = None
        if not self.winfo_exists():
            return
        self.tip = tk.Toplevel(self)
        self.tip.overrideredirect(True)
        self.tip.attributes('-topmost', True)
        tk.Label(self.tip, text=self.title, bg=self.palette.card, fg=self.palette.ink,
                 font=(self.menu.font_family, -round(12*self.scale)),
                 relief='solid', borderwidth=1, padx=6, pady=3).pack()
        self.tip.update_idletasks()
        left, top, right, bottom = self.menu.placement_area
        x, y = clamp_position(self.winfo_rootx()-left, self.winfo_rooty()+self.winfo_height()-top,
                              self.tip.winfo_reqwidth(), self.tip.winfo_reqheight(),
                              right-left, bottom-top)
        self.tip.geometry(f'+{x+left}+{y+top}')

    def _cancel_tip(self):
        if self.tip_job is not None:
            self.after_cancel(self.tip_job)
            self.tip_job = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None

    def _leave(self, event=None):
        self.hover = False
        self._cancel_tip()
        self._draw()

    def _activate(self, event=None):
        self.menu.app.invoke_action(self.action.id)
        return 'break'

    def destroy(self):
        self._cancel_tip()
        super().destroy()


class Submenu(Card):
    def __init__(self, menu, category):
        font = tkfont.Font(menu.app.root, family=menu.font_family, size=-round(13*menu.scale))
        titles = [str(a.title) for a in menu.app.registry.category(category)]
        width = max(round(SUB_WIDTH*menu.scale), min(round(380*menu.scale), max((font.measure(t) for t in titles), default=0) + round(56*menu.scale)))
        super().__init__(menu.app, min(width, menu.winfo_screenwidth() - 16), inset=round(8*menu.scale), radius=round(12*menu.scale), palette=menu.palette)
        self.menu = menu
        self.category = category
        self._build()

    def _build(self):
        tk.Label(self.body, text=CATEGORIES[self.category][0], font=(self.menu.font_family, -round(13*self.menu.scale), 'bold'),
                 bg=self.palette.card, fg=self.palette.ink, anchor='w').pack(fill='x', padx=8, pady=(4, 6))
        if self.category == 'productivity':
            self._reminder_line()
        actions = self.menu.app.registry.category(self.category)
        # No six-item truncation: removing the full-page link must not orphan actions.
        viewport = tk.Frame(self.body, bg=self.palette.card)
        viewport.pack(fill='both', expand=True)
        row_height = self.menu.row_height
        font = tkfont.Font(self, family=self.menu.font_family, size=-round(13*self.menu.scale))
        scroll = tk.Scrollbar(viewport, orient='vertical')
        text_budget = self.card_width-2*self.inset-round(36*self.menu.scale)-scroll.winfo_reqwidth()-8
        labels = [wrap_label('回到待机' if a.id == 'companion.idle' else str(a.title),
                             font.measure, max(1, text_budget)) for a in actions]
        heights = [max(row_height,len(lines)*font.metrics('linespace')+round(8*self.menu.scale)) for lines in labels]
        total_height = sum(heights)
        self.body.update_idletasks()
        reserved = self.body.winfo_reqheight() + 2*self.inset + 16
        height = min(max(row_height, total_height),
                     max(row_height, self.menu.placement_area[3] - self.menu.placement_area[1] - reserved))
        canvas = tk.Canvas(viewport, width=self.card_width - 38, height=height,
                           bg=self.palette.card, bd=0, highlightthickness=0)
        scroll.configure(command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side='left', fill='both', expand=True)
        if total_height > height:
            scroll.pack(side='right', fill='y', before=canvas)
        content = tk.Frame(canvas, bg=self.palette.card)
        window = canvas.create_window(0, 0, anchor='nw', window=content)
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(window, width=e.width))
        content.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        self.action_rows = []
        if not actions:
            tk.Label(content, text='此分类没有可用操作', font=(UI_FONT, 9),
                     fg=self.palette.muted, bg=self.palette.card).pack(padx=8, pady=5)
        for action, lines, action_height in zip(actions, labels, heights):
            row = Row(content, self.menu, shortcut_presentation(action.id, action.title)[1], '\n'.join(lines),
                      command=lambda key=action.id: self.menu.app.invoke_action(key),
                      enabled=self.menu.app.registry.available(action),
                      height=action_height, font_size=9, in_submenu=True)
            row.pack(fill='x')
            self.action_rows.append(row)
            def reveal(event, target=row):
                canvas.update_idletasks()
                total = max(1, content.winfo_reqheight())
                top, bottom = target.winfo_y(), target.winfo_y() + target.winfo_height()
                visible_top = canvas.canvasy(0)
                if top < visible_top:
                    canvas.yview_moveto(top / total)
                elif bottom > visible_top + canvas.winfo_height():
                    canvas.yview_moveto((bottom - canvas.winfo_height()) / total)
            row.bind('<FocusIn>', reveal, add='+')
        def wheel(event):
            step = -1 if getattr(event, 'num', None) == 4 or getattr(event, 'delta', 0) > 0 else 1
            canvas.yview_scroll(step, 'units')
            return 'break'
        def bind_wheel(widget):
            widget.bind('<MouseWheel>', wheel)
            widget.bind('<Button-4>', wheel)
            widget.bind('<Button-5>', wheel)
            for child in widget.winfo_children():
                bind_wheel(child)
        bind_wheel(viewport)
        self.bind('<Escape>', lambda event: self.menu.close())
        self.bind('<Button-3>', lambda event: self.menu.close())
        arrow_navigation(self, self.action_rows)
        self.bind('<Left>', lambda event: self._back())
        self.bind('<FocusOut>', self.menu._schedule_focus_check)

    def _back(self):
        self.menu.close_submenu()
        # Returning focus to the category row would immediately schedule it again.
        self.menu.focus_set()
        return 'break'

    def _reminder_line(self):
        try:
            reminders = [item for item in self.menu.app.store.get('plugin.productivity.reminders', [])
                         if not item.get('done')]
        except Exception:
            reminders = []
        if not reminders:
            return
        try:
            upcoming = min(reminders, key=lambda item: item['due'])
            due = datetime.fromisoformat(upcoming['due']).strftime('%H:%M')
        except (KeyError, ValueError):
            return
        title = upcoming.get('title', '')
        if len(title) > 12:
            title = title[:11] + '…'
        tk.Label(self.body, text=f'下次提醒 {due} · {title}', font=(UI_FONT, 7),
                 fg=self.palette.muted, bg=self.palette.card, anchor='w').pack(fill='x', padx=10, pady=(0, 2))

    def finish(self, x, y, focus=False):
        return super().finish(x, y, focus=False)


class ContextMenu(Card):
    def __init__(self, app, x, y):
        self.quick_actions = tuple(recommended_actions(app.registry, app.store))
        self.scale, self.font_family = menu_fonts(app.root)
        width, self.row_height = menu_metrics(app.root, self.scale, self.font_family, self.quick_actions)
        super().__init__(app, width, inset=round(8*self.scale), radius=round(12*self.scale), palette=menu_palette())
        self.flyout = None
        self.submenu_job = None
        self.active_anchor = None
        self.category_rows = {}
        self.focus_job = None
        self.pointer_job = None
        self.pointer_observer = None
        rect, self.placement_area = popup_anchor(app)
        self.placement_obstacles = [rect] if rect[2] > rect[0] and rect[3] > rect[1] else []
        self.avatar_image = None
        try:
            path = BASE / 'assets/ui/menu-portrait-lavender.png'
            size = round(32*self.scale)
            if Image is not None:
                self.avatar_image = ImageTk.PhotoImage(_portrait(size), master=app.root)
            else:
                # Tk has native PNG support; use the SAME new portrait even in
                # the documented no-Pillow basic mode (integer downsampling).
                image = tk.PhotoImage(master=app.root,file=str(path))
                factor = max(1, (max(image.width(),image.height())+size-1)//size)
                self.avatar_image = image.subsample(factor,factor)
        except (OSError, tk.TclError):
            # An explicit placeholder is preferable to silently restoring the old avatar.
            self.avatar_image = None
        self._build()
        self.finish(x + 6, y + 6)
        self.bind('<Escape>', lambda event: self.close())
        self.bind('<Button-3>', lambda event: self.close())
        self.bind('<FocusOut>', self._schedule_focus_check)
        arrow_navigation(self, self.category_rows.values())
        for number, tile in enumerate(self.quick_buttons, 1):
            self.bind(f'<Key-{number}>', tile._activate)
        self.bind('<Key-w>', lambda _: self._open_home('workbench'))
        self.bind('<Key-h>', lambda _: self._open_home())
        self.pointer_observer = PopupClicks()
        self.pointer_job = self.after(20, self._check_pointer)
        self._sync_menu(True)

    def _sync_menu(self, opened):
        renderer = getattr(self.app, 'renderer', None)
        if renderer and renderer.ready:
            renderer.state(menuOpen=opened)

    def _check_pointer(self):
        self.pointer_job = None
        for x, y in self.pointer_observer.drain():
            inside = any(window is not None and window.winfo_exists() and
                         window.winfo_rootx() <= x < window.winfo_rootx() + window.winfo_width() and
                         window.winfo_rooty() <= y < window.winfo_rooty() + window.winfo_height()
                         for window in (self, self.flyout))
            if not inside:
                self.close()
                return
        self.pointer_job = self.after(20, self._check_pointer)

    def _build(self):
        px = lambda value: max(1, round(value*self.scale))
        header = tk.Frame(self.body, bg=self.palette.card)
        header.pack(fill='x', pady=(0, px(6)))
        avatar = tk.Canvas(header, width=px(32), height=px(32), bg=self.palette.card, highlightthickness=0)
        avatar.pack(side='left', padx=(px(2), px(9)))
        if self.avatar_image is not None:
            avatar.create_image(px(16), px(16), image=self.avatar_image)
        else:
            avatar.create_oval(2, 2, px(30), px(30), fill=self.palette.hover, outline=self.palette.line)
            avatar.create_text(px(16), px(16), text='汐', fill=self.palette.accent,
                               font=(self.font_family, -px(16), 'bold'))
        tk.Label(header, text=self._status_line(), font=(self.font_family, -px(13), 'bold'),
                 fg=self.palette.ink, bg=self.palette.card).pack(side='left')
        MenuHomeButton(header, self, 'workbench').pack(side='right', padx=px(2))
        home = MenuHomeButton(header, self)
        home.pack(side='right', padx=px(2))
        plugins = getattr(getattr(self.app, 'plugins', None), 'plugins', {})
        service = getattr(plugins.get('productivity'), 'timer', None)
        if service and service.current:
            self.timer_strip = MenuTimer(self.body, self, service)
            self.timer_strip.pack(fill='x', padx=px(4), pady=(0, px(5)))
        quick = tk.Frame(self.body, bg=self.palette.card)
        quick.pack(fill='x', pady=(0, px(5)), padx=px(2))
        self.quick_buttons = []
        for index, action in enumerate(self.quick_actions):
            quick.columnconfigure(index, weight=1, uniform='quick')
            button = QuickButton(quick, self, action)
            button.grid(row=0, column=index, sticky='nsew', padx=px(2))
            self.quick_buttons.append(button)
        tk.Frame(self.body, bg=self.palette.line, height=1).pack(fill='x', padx=5, pady=(1, 4))
        self.category_view = tk.Frame(self.body, bg=self.palette.card)
        self.category_view.pack(fill='x', padx=px(2))
        self.category_canvas = tk.Canvas(self.category_view, bg=self.palette.card,
            width=self.card_width-2*self.inset-px(4), height=len(CATEGORIES)*self.row_height,
            highlightthickness=0, bd=0)
        self.category_scroll = tk.Scrollbar(self.category_view, orient='vertical', command=self.category_canvas.yview)
        self.category_canvas.configure(yscrollcommand=self.category_scroll.set)
        self.category_canvas.pack(side='left', fill='both', expand=True)
        category_content = tk.Frame(self.category_canvas, bg=self.palette.card)
        category_window = self.category_canvas.create_window(0,0,anchor='nw',window=category_content)
        self.category_canvas.bind('<Configure>',lambda event:self.category_canvas.itemconfigure(category_window,width=event.width))
        category_content.bind('<Configure>',lambda event:self.category_canvas.configure(scrollregion=self.category_canvas.bbox('all')))
        for category, (title, _) in CATEGORIES.items():
            row = Row(category_content, self, CATEGORY_ICONS[category], title, chevron=True,
                      category=category, height=self.row_height)
            row.pack(fill='x')
            self.category_rows[category] = row
            row.bind('<FocusIn>',lambda event,target=row:self._reveal_category(target),add='+')
        def wheel(event):
            self.close_submenu()
            step = -1 if getattr(event,'num',None)==4 or getattr(event,'delta',0)>0 else 1
            self.category_canvas.yview_scroll(step,'units')
            return 'break'
        def bind_wheel(widget):
            for event in ('<MouseWheel>','<Button-4>','<Button-5>'):
                widget.bind(event,wheel)
            for child in widget.winfo_children():
                bind_wheel(child)
        bind_wheel(self.category_view)
        tk.Frame(self.body, bg=self.palette.line, height=1).pack(fill='x', padx=5, pady=4)
        bottom = tk.Frame(self.body, bg=self.palette.card)
        bottom.pack(fill='x', pady=(0, 2))
        Row(bottom, self, 'eye' if self.app.pet_hidden else 'eye_off', '显示宠物' if self.app.pet_hidden else '隐藏宠物',
            command=self.app.toggle_pet_visibility, height=self.row_height).pack(side='left', fill='x', expand=True)
        Row(bottom, self, 'power', '退出桌宠', command=self.app.close,
            danger=True, height=self.row_height).pack(side='right', fill='x', expand=True)
        # Keep header/shortcuts/footer visible on short or high-DPI screens;
        # only the middle category list scrolls when it cannot fit.
        self.body.update_idletasks()
        total = len(CATEGORIES)*self.row_height
        non_list = self.body.winfo_reqheight()-total+2*self.inset
        available = max(self.row_height,self.placement_area[3]-self.placement_area[1]-16-non_list)
        if total > available:
            self.category_canvas.configure(height=available)
            self.category_scroll.pack(side='right',fill='y',before=self.category_canvas)

    def _reveal_category(self, row):
        self.category_canvas.update_idletasks()
        total=len(CATEGORIES)*self.row_height
        top,bottom=row.winfo_y(),row.winfo_y()+row.winfo_height()
        current=self.category_canvas.canvasy(0)
        if top<current:
            self.category_canvas.yview_moveto(top/total)
        elif bottom>current+self.category_canvas.winfo_height():
            self.category_canvas.yview_moveto((bottom-self.category_canvas.winfo_height())/total)

    def _open_home(self, page='home'):
        self.close()
        if page == 'home':
            self.app.show_hub()
        else:
            self.app.show_hub(page)
        return 'break'

    def _status_line(self):
        try:
            if self.app.store.get('dnd', False):
                return '免打扰'
            if getattr(self.app, 'focused', False):
                return '专注中'
        except Exception:
            pass
        return '小汐'

    def schedule_submenu(self, anchor):
        self._cancel_submenu_job()
        if self.flyout is not None and self.active_anchor is anchor:
            return
        if self.flyout is not None:
            self.close_submenu()
        self.submenu_job = self.after(155, lambda: self.open_submenu(anchor))

    def open_submenu(self, anchor):
        self._cancel_submenu_job()
        if self.flyout is not None and self.active_anchor is anchor:
            return
        self.close_submenu()
        self.active_anchor = anchor
        submenu = Submenu(self, anchor.category)
        self.flyout = submenu
        x = self.winfo_rootx() + self.winfo_width() + 12
        y = anchor.winfo_rooty() - 6
        pet_rect = self.placement_obstacles[0] if self.placement_obstacles else None
        # Continue away from the pet, instead of opening back across its body.
        open_left = pet_rect and self.winfo_rootx() + self.winfo_width() / 2 < (pet_rect[0] + pet_rect[2]) / 2
        if open_left or x + submenu.card_width > self.placement_area[2] - 8:
            x = self.winfo_rootx() - submenu.card_width - 12
        submenu.placement_obstacles = self.placement_obstacles + [
            (self.winfo_rootx(), self.winfo_rooty(),
             self.winfo_rootx() + self.winfo_width(), self.winfo_rooty() + self.winfo_height())]
        submenu.placement_area = self.placement_area
        submenu.finish(x, y, focus=False)

    def close_submenu(self):
        self._cancel_submenu_job()
        flyout, self.flyout = self.flyout, None
        self.active_anchor = None
        if flyout is not None:
            try:
                flyout.destroy()
            except tk.TclError:
                pass

    def _cancel_submenu_job(self):
        if self.submenu_job is not None:
            try:
                self.after_cancel(self.submenu_job)
            except tk.TclError:
                pass
            self.submenu_job = None

    def _schedule_focus_check(self, event=None):
        if getattr(self, '_closing', False):
            return
        # Focus can move through several child widgets on its way to a flyout.
        # Resolve once after that event batch, without restarting a delay.
        if self.focus_job is None:
            self.focus_job = self.after_idle(self._check_focus)

    def _check_focus(self):
        self.focus_job = None
        if not self.winfo_exists():
            return
        try:
            focus = self.focus_get()
        except Exception:
            focus = None
        widget = focus
        while widget is not None:
            if widget is self or (self.flyout is not None and widget is self.flyout):
                return
            widget = getattr(widget, 'master', None)
        self.close()

    def close(self):
        if getattr(self.app, 'context_popup', None) is self:
            self.app.context_popup = None
        self.destroy()

    def destroy(self):
        if getattr(self, '_closing', False):
            return
        self._closing = True
        self._sync_menu(False)
        observer = getattr(self, 'pointer_observer', None)
        if observer is not None:
            observer.close()
        pointer_job = getattr(self, 'pointer_job', None)
        if pointer_job is not None:
            self.after_cancel(pointer_job)
            self.pointer_job = None
        if self.focus_job is not None:
            self.after_cancel(self.focus_job)
            self.focus_job = None
        self._cancel_submenu_job()
        flyout, self.flyout = self.flyout, None
        if flyout is not None:
            try:
                flyout.destroy()
            except tk.TclError:
                pass
        super().destroy()
