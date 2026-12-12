"""Full usage dashboard (U1): category donut and rounded application rows."""
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from datetime import datetime, timedelta

from desktop_pet.menu import (
    CARD, CAPTION, HOVER, ICON, INK, MUTED, SEP, UI_FONT, Card, icon_family,
    usage_text,
)
from desktop_pet import apps
from desktop_pet.ui import SOFT, fit_text
from desktop_pet.graphics import rounded_rect, donut
from desktop_pet.usage_views import current_screen_entries, screen_records
from desktop_pet.responsive import AdaptiveCanvas, ContentDensity


class UsageContent(tk.Frame):
    """The same charts can be mounted inside the home or a compatibility window."""
    _density_island = True

    def __init__(self, app, parent, manage=None, embedded=True):
        super().__init__(parent, bg=CARD)
        self.body = self
        self.app = app
        self.manage_callback = manage
        self.embedded = embedded
        self.period = tk.StringVar(value='今天')
        self.scope = tk.StringVar(value=app.store.get('usage.view', 'screen'))
        self._drag = None
        self._records = []
        self._hidden = 0
        self._draw_job = None
        self._build()
        self.content_density = ContentDensity(self.body)
        self.bind('<Destroy>', self._cancel_jobs, add='+')
        self.refresh()
        self._refresh_job = self.after(2000, self._refresh_visible)

    def _cancel_jobs(self, event):
        if event.widget is self:
            for name in ('_refresh_job', '_draw_job'):
                if getattr(self, name, None):
                    self.after_cancel(getattr(self, name))
                    setattr(self, name, None)

    def _build(self):
        self.scope_style = f'UsageScope{id(self)}.Toolbutton'
        self.scope_bar = tk.Frame(self.body, bg=CARD)
        self.scope_bar.pack(side='top', fill='x', padx=24, pady=(10, 4))
        for label, value in [('屏幕上的应用', 'screen'), ('全部记录', 'all')]:
            ttk.Radiobutton(self.scope_bar, text=label, value=value,
                            variable=self.scope, command=self._change_scope,
                            style=self.scope_style).pack(side='left', padx=(0, 6))
        footer = tk.Frame(self.body, bg=CARD)
        footer.pack(side='bottom', fill='x', padx=24, pady=10)
        self.footer_text = tk.Label(footer, text='数据仅保存在本地', bg=CARD,
                                    fg=CAPTION, font=(UI_FONT, 8))
        self.footer_text.pack(side='left')
        self.manage = tk.Label(footer, text='管理分类 / 限时', font=(UI_FONT, 8),
                               bg=CARD, fg=MUTED, cursor='hand2')
        self.manage.pack(side='right')
        self.manage.bind('<Button-1>', self._manage)
        host = tk.Frame(self.body, bg=CARD)
        host.pack(fill='both', expand=True)
        self.content_canvas = AdaptiveCanvas(host, width=560, height=580, bg=CARD,
                                highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(host, orient='vertical', command=self.content_canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self.content_canvas.pack(side='left', fill='both', expand=True)
        self.content_canvas.configure(yscrollcommand=scrollbar.set)
        self.content_canvas.bind('<Configure>', self._schedule_draw)
        self.content_canvas.bind('<MouseWheel>', self._scroll)
        self.period_menu = tk.OptionMenu(
            self.scope_bar, self.period, '今天', '最近7天', '最近30天',
            command=lambda value: self.refresh())
        self.period_menu.configure(bg=SOFT, fg=INK, activebackground=HOVER,
                                   relief='flat', bd=0, highlightthickness=0,
                                   font=(UI_FONT, 8), cursor='hand2')
        self.period_menu.pack(side='right')

    def _change_scope(self):
        self.app.store.set('usage.view', self.scope.get())
        self.content_canvas.yview_moveto(0)
        self.refresh()

    def _refresh_visible(self):
        if self.winfo_viewable():
            self.refresh()
        self._refresh_job = self.after(2000, self._refresh_visible)

    def _scroll(self, event):
        if event.delta:
            self.content_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    def _start_drag(self, event):
        self._drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _move_drag(self, event):
        if self._drag:
            self.geometry(f'+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}')

    def _end_drag(self, event=None):
        self._drag = None

    def _manage(self, event=None):
        if self.manage_callback:
            self.manage_callback()
        else:
            self.app.show_panel('usage')

    def _load(self):
        days = {'今天': 1, '最近7天': 7, '最近30天': 30}[self.period.get()]
        grouped = {}
        hidden = 0
        for offset in range(days):
            day = (datetime.now() - timedelta(days=offset)).date().isoformat()
            for record in self.app.store.usage_records(day, include_hidden=True):
                if record.hidden:
                    hidden += 1
                    continue
                item = grouped.setdefault(record.id, {
                    'record': record, 'seconds': 0.0,
                    'variants': 0,
                })
                item['seconds'] += record.seconds
                item['variants'] = max(item['variants'], record.variants)
        records = []
        for item in grouped.values():
            record = item['record']
            records.append(apps.UsageRecord(
                record.id, record.display, record.category, item['seconds'],
                variants=item['variants']))
        records.sort(key=lambda record: record.seconds, reverse=True)
        if self.scope.get() == 'screen':
            records = screen_records(records, current_screen_entries(self.app))
        return records, hidden

    def refresh(self):
        self._records, self._hidden = self._load()
        self._draw()

    def _schedule_draw(self, event=None):
        if self._draw_job:
            self.after_cancel(self._draw_job)
        self._draw_job = self.after(35, self._draw)

    def _draw(self):
        if self._draw_job:
            self.after_cancel(self._draw_job)
        self._draw_job = None
        c = self.content_canvas
        window = self.winfo_toplevel()
        density = ContentDensity.for_window(window.winfo_width(), window.winfo_height())
        self.content_density.apply(density)
        ttk.Style(self).configure(self.scope_style, font=(UI_FONT, round(9 * density)),
                                  padding=(round(8 * density), round(5 * density)))
        c.density = density
        c.delete('all')
        width = max(520, c.winfo_width() / density)
        height = max(360, c.winfo_height() / density)
        records = self._records
        total = sum(record.seconds for record in records)
        period_label = self.period.get()
        text_width = tkfont.Font(c, family=UI_FONT, size=9).measure('应用名称与分类信息')
        # Give the chart and table their own space on a wide screen. Text keeps
        # the system's font size instead of stretching a centred composition.
        self.wide_layout = width >= max(920, text_width * 5)
        heading_font = tkfont.Font(c, family=UI_FONT, size=round(15 * density), weight='bold')
        subtitle_font = tkfont.Font(c, family=UI_FONT, size=round(8 * density))
        subtitle_y = 12 if self.embedded else 12 + heading_font.metrics('linespace') / density + 6
        summary_y = subtitle_y + subtitle_font.metrics('linespace') / density + 20
        extra_y = summary_y - 72
        if not self.embedded:
            c.create_text(24, 12, text='使用统计', anchor='nw',
                          font=(UI_FONT, 15, 'bold'), fill=INK)
        c.create_text(24, subtitle_y, text=f'{period_label} · {usage_text(total)} · '
                                   f'{len(records)} 个应用 · ' + ('当前在屏幕上' if self.scope.get() == 'screen' else '完整使用记录'),
                      anchor='nw', font=(UI_FONT, 8), fill=MUTED)

        if not records:
            c.create_text(width / 2, 180, text=('当前没有其他可见主窗口' if self.scope.get() == 'screen' else '所选时间还没有应用记录'), anchor='center',
                          font=(UI_FONT, 10), fill=MUTED)
        else:
            categories = apps.category_totals(records)
            order = [key for key in apps.CATEGORY_ORDER if categories.get(key)]
            if self.wide_layout:
                overview_width = min(580, max(300, width * .30))
                overview_bottom = max(540, height - 20)
                rounded_rect(c, 24, summary_y, overview_width, overview_bottom, 14, SOFT)
                radius = min(148, (overview_width - 64) / 2,
                             max(84, (height - 340) / 3))
                cx, cy = (overview_width + 24) / 2, summary_y + 36 + radius
                legend_x, legend_y = 44, cy + radius + 32
                legend_width = overview_width - 68
                details_x, details_y = overview_width + 28, summary_y + 6
                details_width = width - details_x - 24
            else:
                cx, cy, radius = 100, 154 + extra_y, 62
                legend_x, legend_y, legend_width = 196, summary_y + 6, width - 228
                details_x, details_y, details_width = 24, 258 + extra_y, width - 48
            if total > 0:
                self._draw_donut(cx, cy, radius, radius * .28, categories, total, order)
                self._draw_legend(legend_x, legend_y, categories, total, order, legend_width)
            else:
                c.create_text(cx if self.wide_layout else width / 2, 150,
                              text='应用已打开，尚未产生使用时长', width=legend_width,
                              font=(UI_FONT, 10), fill=MUTED)
            c.create_text(details_x, details_y, text='应用明细', anchor='nw',
                          font=(UI_FONT, 9, 'bold'), fill=INK)
            c.create_text(width - 24, details_y + 2, text='按时长排序', anchor='ne',
                          font=(UI_FONT, 7), fill=CAPTION)
            table_bottom = self._draw_rows(details_x, details_y + 30, details_width, records)
        bottom = (max(overview_bottom, table_bottom + 20) if self.wide_layout else
                  table_bottom + 20) if records else 360
        c.configure(scrollregion=(0, 0, width * density, max(height, bottom) * density))
        self.footer_text.configure(text=('仅主窗口 · 排除最小化及后台进程' if self.scope.get() == 'screen'
                                         else f'本地记录 · 已隐藏 {self._hidden} 个系统项'))

    def _draw_donut(self, cx, cy, radius, width, categories, total, order):
        c = self.content_canvas
        value_size = 16 if radius >= 100 else 12
        if donut(c, cx, cy, radius, width,
                 [(categories[key] / total, apps.CATEGORIES[key][1]) for key in order], CARD):
            c.create_text(cx, cy - 12, text=usage_text(total), anchor='center',
                          font=(UI_FONT, value_size, 'bold'), fill=INK)
            c.create_text(cx, cy + 18, text='总计', font=(UI_FONT, 7), fill=CAPTION)
            return
        bbox = [cx - radius, cy - radius, cx + radius, cy + radius]
        if not order:
            c.create_oval(*bbox, outline='#E3EADF', width=width)
        start = 90
        for key in order:
            value = categories[key]
            extent = -360 * value / total
            gap = 2.5
            c.create_arc(*bbox, start=start - gap, extent=extent + gap,
                         style='pieslice', fill=apps.CATEGORIES[key][1],
                         outline='')
            start += extent
        inner = radius - width
        c.create_oval(cx - inner, cy - inner, cx + inner, cy + inner,
                      fill=CARD, outline='')
        c.create_text(cx, cy - 12, text=usage_text(total), anchor='center',
                      font=(UI_FONT, value_size, 'bold'), fill=INK)
        c.create_text(cx, cy + 18, text='总计', anchor='center',
                      font=(UI_FONT, 7), fill=MUTED)

    def _draw_legend(self, x, y, categories, total, order, width=220):
        c = self.content_canvas
        for index, key in enumerate(order):
            top = y + index * 30
            label, color, _ = apps.CATEGORIES[key]
            c.create_oval(x, top + 5, x + 8, top + 13, fill=color, outline='')
            c.create_text(x + 16, top, text=label, anchor='nw',
                          font=(UI_FONT, 9, 'bold'), fill=INK)
            c.create_text(x + width - 54, top + 1, text=usage_text(categories[key]),
                          anchor='ne', font=(UI_FONT, 8), fill=MUTED)
            pct = categories[key] / total if total else 0
            c.create_text(x + width, top, text=f'{pct:.0%}', anchor='ne',
                          font=(UI_FONT, 8, 'bold'), fill=color)

    def _draw_rows(self, x, y, width, records):
        c = self.content_canvas
        maximum = max(1, max((record.seconds for record in records), default=0))
        name_font = tkfont.Font(c, family=UI_FONT, size=round(9 * c.density), weight='bold')
        measure = lambda text: name_font.measure(text) / c.density
        table = self.wide_layout and width >= max(700, measure('应用名称') * 9)
        row_height = max(50, min(64, c.winfo_height() / c.density / 14)) if table else 50
        for index, record in enumerate(records):
            top = y + index * row_height
            color = apps.CATEGORIES[record.category][1]
            if index % 2 == 0:
                rounded_rect(c, x - 8, top - 6, x + width, top + row_height - 10, 8, SOFT)
            c.create_oval(x, top + 5, x + 8, top + 13, fill=color, outline='')
            c.create_text(x + 14, top, text=fit_text(record.display, measure,
                                                  width * .34 - 24 if table else width - 110), anchor='nw',
                          font=(UI_FONT, 9, 'bold'), fill=INK)
            if record.id == 'java':
                label = '待识别'
            elif record.variants > 1:
                label = f'合并 {record.variants} 进程'
            else:
                label = ''
            c.create_text(x + width - 4, top, text=usage_text(record.seconds),
                          anchor='ne', font=(UI_FONT, 9, 'bold'), fill=INK)
            category = record.label + (' · ' + label if label else '')
            c.create_text(x + width * .36 if table else x + 14, top + (1 if table else 18),
                          text=category, anchor='nw',
                          font=(UI_FONT, 7), fill=MUTED)
            track_left = x + width * .58 if table else x + 100
            track_right = x + width - (100 if table else 10)
            track_top = top + (8 if table else 32)
            track = [track_left, track_top, track_right, track_top + 6]
            rounded_rect(c, *track, 3, '#EBEFE6')
            if record.seconds > 0:
                fill_width = max(3, (track_right - track_left) * min(1, record.seconds / maximum))
                rounded_rect(c, track_left, track_top, track_left + fill_width, track_top + 6, 3, color)
        return y + len(records) * row_height


class UsageDashboard(Card):
    """Compatibility wrapper; normal application navigation uses the home."""
    _load = UsageContent._load

    def __init__(self, app):
        super().__init__(app, 580, native=True, height=600,
                         minimum=(560, 460), settings_key='usage')
        self.title('小汐 · 使用统计')
        self.view = UsageContent(app, self.body, embedded=False)
        self.view.pack(fill='both', expand=True)
        self.protocol('WM_DELETE_WINDOW', self.hide)
        self.finish(40, 40)

    def __getattr__(self, name):
        view = self.__dict__.get('view')
        if view is not None:
            return getattr(view, name)
        raise AttributeError(name)

    def show(self):
        self.deiconify()
        self.view.refresh()

    def hide(self):
        self.withdraw()
