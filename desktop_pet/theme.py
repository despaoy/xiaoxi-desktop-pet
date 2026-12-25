"""Shared colors for the Tk menus and Qt hub."""
from typing import NamedTuple


class Palette(NamedTuple):
    card: str
    line: str
    soft: str
    hover: str
    accent: str
    ink: str
    muted: str
    disabled: str
    danger: str
    warning: str


LIGHT = Palette('#ffffff', '#e4e7f1', '#f4f5fc', '#eeecff', '#5743c4',
                '#252941', '#69728d', '#959db3', '#b3445a', '#fdf1f3')
DARK = Palette('#22263a', '#353b52', '#2d334b', '#404061', '#c1b5ff',
               '#f0f1ff', '#b6bad3', '#828ba9', '#ff9bab', '#502f44')
