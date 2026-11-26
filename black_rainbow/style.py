"""Immutable ANSI text styles; terminal capabilities are handled by Terminal."""

from __future__ import annotations

from dataclasses import dataclass
import re

Color = str | int | tuple[int, int, int]
RESET = "\033[0m"
BOLD, DIM, ITALIC = "\033[1m", "\033[2m", "\033[3m"
UNDERLINE, BLINK, REVERSE, STRIKETHROUGH = "\033[4m", "\033[5m", "\033[7m", "\033[9m"
_COLORS = dict(zip(("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"), range(30, 38)))
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


def strip_ansi(text: str) -> str:
    """Remove CSI/OSC terminal sequences, for plain output and assertions."""
    return _ANSI.sub("", text)


def _color_code(color: Color, background: bool) -> str:
    """Validate a named, indexed or RGB color and produce its SGR sequence."""
    mode = 48 if background else 38
    if isinstance(color, str):
        name = color.lower()
        bright = name.startswith("bright_")
        name = name.removeprefix("bright_")
        if name not in _COLORS:
            raise ValueError(f"Unknown color: {color!r}")
        return f"\033[{_COLORS[name] + (60 if bright else 0) + (10 if background else 0)}m"
    if type(color) is int:
        if not 0 <= color <= 255:
            raise ValueError("Color index must be between 0 and 255.")
        return f"\033[{mode};5;{color}m"
    if isinstance(color, tuple) and len(color) == 3:
        if not all(type(channel) is int and 0 <= channel <= 255 for channel in color):
            raise ValueError("RGB channels must be integers between 0 and 255.")
        return f"\033[{mode};2;{color[0]};{color[1]};{color[2]}m"
    raise TypeError("Color must be a name, an integer index or an RGB tuple.")


@dataclass(frozen=True)
class Style:
    """A reusable, immutable text style.

    Colors accept names (including ``bright_red``), indices 0..255 or RGB
    tuples. Applying a style returns ANSI text; Terminal removes color when
    appropriate. Nested styles restore the outer style after an inner reset.

    Example::

        warning = Style(fg="yellow", bold=True)
        message = warning("Check your settings")
    """

    fg: Color | None = None
    bg: Color | None = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    blink: bool = False
    reverse: bool = False
    strikethrough: bool = False

    def __post_init__(self) -> None:
        # Validate at construction, rather than midway through a render.
        if self.fg is not None:
            _color_code(self.fg, False)
        if self.bg is not None:
            _color_code(self.bg, True)

    def __call__(self, text: str) -> str:
        """Style text without mutating either this style or the original text."""
        flags = ((self.bold, BOLD), (self.dim, DIM), (self.italic, ITALIC),
                 (self.underline, UNDERLINE), (self.blink, BLINK),
                 (self.reverse, REVERSE), (self.strikethrough, STRIKETHROUGH))
        start = "".join(code for enabled, code in flags if enabled)
        if self.fg is not None:
            start += _color_code(self.fg, False)
        if self.bg is not None:
            start += _color_code(self.bg, True)
        return f"{start}{text.replace(RESET, RESET + start)}{RESET}" if start else text
