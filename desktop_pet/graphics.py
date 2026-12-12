"""Antialiased Canvas surfaces. Text remains native, sharp Tk text."""
from functools import lru_cache
import _tkinter

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    Image = ImageDraw = ImageTk = None


@lru_cache(maxsize=64)
def rounded_bitmap(width, height, radius, fill):
    scale = 4
    image = Image.new('RGBA', (width * scale, height * scale))
    ImageDraw.Draw(image).rounded_rectangle(
        (0, 0, width * scale - 1, height * scale - 1),
        radius=radius * scale, fill=fill)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def canvas_image(canvas, x, y, image, tags=()):
    # Canvas does not retain Python PhotoImage objects. Release deleted items on
    # every redraw, retaining exactly the images still used by this canvas.
    refs = getattr(canvas, '_surface_images', {})
    live = set(canvas.find_all())
    refs = {item: photo for item, photo in refs.items() if item in live}
    photo = ImageTk.PhotoImage(image, master=canvas)
    item = canvas.create_image(x, y, image=photo, anchor='nw', tags=tags)
    refs[item] = photo
    canvas._surface_images = refs
    return item


def rounded_rect(canvas, x1, y1, x2, y2, radius, fill, tags=()):
    density = getattr(canvas, 'density', 1)
    width, height = max(1, round((x2 - x1) * density)), max(1, round((y2 - y1) * density))
    radius = max(0, min(round(radius * density), width // 2, height // 2))
    if (Image is not None and isinstance(getattr(canvas, 'tk', None), _tkinter.TkappType)
            and str(canvas.cget('bg')).lower() != '#fe00fe'):
        rgb = tuple(channel // 257 for channel in canvas.winfo_rgb(fill))
        return canvas_image(canvas, x1, y1,
                            rounded_bitmap(width, height, radius, rgb), tags)
    # Headless previews / minimal Python installs retain a native fallback.
    radius /= density
    d = radius * 2
    for box, start in (((x1, y1, x1+d, y1+d), 90),
                       ((x2-d, y1, x2, y1+d), 0),
                       ((x1, y2-d, x1+d, y2), 180),
                       ((x2-d, y2-d, x2, y2), 270)):
        canvas.create_arc(*box, start=start, extent=90, fill=fill, outline=fill, tags=tags)
    canvas.create_rectangle(x1+radius, y1, x2-radius, y2, fill=fill, outline=fill, tags=tags)
    return canvas.create_rectangle(x1, y1+radius, x2, y2-radius, fill=fill, outline=fill, tags=tags)


def donut(canvas, cx, cy, radius, width, segments, background):
    if Image is None:
        return False
    density = getattr(canvas, 'density', 1)
    scale, diameter = 4, round((radius * 2 + 4) * density)
    image = Image.new('RGBA', (diameter * scale, diameter * scale))
    draw = ImageDraw.Draw(image)
    edge = 2 * density
    box = (edge * scale, edge * scale, (diameter - edge) * scale, (diameter - edge) * scale)
    angle = -90
    for fraction, color in segments:
        end = angle + fraction * 360
        if fraction > 0:
            draw.pieslice(box, angle + 1, max(angle + 1, end - 1), fill=color)
        angle = end
    inset = (width + 2) * density * scale
    draw.ellipse((inset, inset, diameter * scale - inset, diameter * scale - inset), fill=background)
    canvas_image(canvas, cx - radius - 2, cy - radius - 2,
                 image.resize((diameter, diameter), Image.Resampling.LANCZOS))
    return True
