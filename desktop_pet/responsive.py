"""Per-window, bounded density changes; layout remains free to reflow."""
import tkinter as tk
import tkinter.font as tkfont
from weakref import WeakKeyDictionary


class AdaptiveCanvas(tk.Canvas):
    """Draw in design units while rasterising text and shapes at actual size."""
    density = 1.0

    def _create(self, itemType, args, kw):
        if self.density != 1:
            args = tuple(value * self.density for value in tk._flatten(args))
            kw = dict(kw)
            for key in ('width', 'activewidth', 'disabledwidth'):
                if isinstance(kw.get(key), (int, float)):
                    kw[key] *= self.density
            font = kw.get('font')
            if isinstance(font, tuple) and len(font) > 1 and isinstance(font[1], (int, float)):
                kw['font'] = (font[0], round(font[1] * self.density), *font[2:])
        return super()._create(itemType, args, kw)


class ContentDensity:
    """Cache original metrics, so repeated resize cycles never compound sizes."""
    def __init__(self, container):
        self.container = container
        self.metrics = WeakKeyDictionary()
        self.scale = 1.0

    @staticmethod
    def for_window(width, height):
        # Increase comfort only when BOTH axes have spare room. A short, wide
        # window must remain compact, and no control is enlarged without limit.
        return round(min(1.4, max(1.0, min(width / 1100, height / 780))), 2)

    def apply(self, scale):
        self.scale = scale
        self._visit(self.container)

    def _visit(self, widget):
        if widget is not self.container and getattr(widget, '_density_island', False):
            return
        if widget not in self.metrics:
            values = {'pixels': {}, 'padding': {}}
            if not hasattr(widget, 'set_density'):
                if isinstance(widget, (tk.Frame, tk.Canvas)) and not getattr(widget, '_density_managed', False):
                    for name in ('width', 'height'):
                        values['pixels'][name] = int(float(str(widget.cget(name))))
                if 'font' in widget.keys():
                    font = tkfont.Font(widget, font=widget.cget('font'))
                    values['font'] = (font, font.actual('size'))
                if isinstance(widget, (tk.Label, tk.Menubutton)):
                    for name in ('padx', 'pady'):
                        values['pixels'][name] = int(float(str(widget.cget(name))))
            if not getattr(widget, '_density_layout', False):
                manager = widget.winfo_manager()
                if manager in ('pack', 'grid'):
                    info = widget.pack_info() if manager == 'pack' else widget.grid_info()
                    values['manager'] = manager
                    for key in ('padx', 'pady', 'ipadx', 'ipady'):
                        value = info.get(key, 0)
                        parts = value if isinstance(value, (list, tuple)) else widget.tk.splitlist(str(value))
                        values['padding'][key] = tuple(int(v) for v in parts)
            self.metrics[widget] = values
        values = self.metrics[widget]
        previous = values.get('scale')
        if previous != self.scale:
            if hasattr(widget, 'set_density'):
                widget.set_density(self.scale)
            else:
                widget.configure(**{key: round(value * self.scale) for key, value in values['pixels'].items()})
                if 'font' in values:
                    font, size = values['font']
                    font.configure(size=round(size * self.scale))
                    widget.configure(font=font)
            manager = values.get('manager')
            if manager == widget.winfo_manager():
                padding = {key: tuple(round(v * self.scale) for v in parts)
                           for key, parts in values['padding'].items()}
                if manager == 'pack':
                    widget.pack_configure(**padding)
                elif manager == 'grid':
                    widget.grid_configure(**padding)
            if getattr(widget, '_density_image', None) is not None:
                from PIL import Image, ImageTk
                size = round(48 * self.scale)
                widget._density_photo = ImageTk.PhotoImage(widget._density_image.resize(
                    (size, size), Image.Resampling.LANCZOS), master=widget)
                widget.itemconfigure(widget._density_item, image=widget._density_photo)
                widget.coords(widget._density_item, size / 2, size / 2)
            values['scale'] = self.scale
        for child in widget.winfo_children():
            self._visit(child)
