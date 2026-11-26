"""Terminal lifecycle and frame output, using only the Python standard library."""

from __future__ import annotations

import os
import shutil
import sys
from typing import TextIO

from .style import strip_ansi
from .utils import KeyReader


class Terminal:
    """A terminal session that restores input, cursor and console mode on exit.

    ANSI is detected from the output TTY, TERM and Windows console support.
    ``color=False`` or NO_COLOR disables styles without disabling screen
    control. ``ansi=False`` selects plain frames for redirected/limited output.
    On terminals without cursor control, frames are appended as ordinary text.
    ``alternate_screen=False`` keeps output in the main terminal buffer.

    This is a line-oriented renderer: long lines wrap according to the terminal
    and content taller than the viewport may scroll. It is not a cell layout
    engine. Full interactive behavior requires an actual console or POSIX TTY.
    """

    def __init__(
        self,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
        *,
        ansi: bool | None = None,
        color: bool | None = None,
        alternate_screen: bool = True,
        escape_delay: float = 0.035,
    ) -> None:
        self.input = input_stream if input_stream is not None else sys.stdin
        self.output = output_stream if output_stream is not None else sys.stdout
        self.reader = KeyReader(self.input, escape_delay=escape_delay)
        self._ansi_option, self._color_option = ansi, color
        self.alternate_screen = alternate_screen
        self.ansi = False
        self.color = False
        self._last_frame: str | None = None
        self._last_size: os.terminal_size | None = None
        self._windows_mode = None

    @property
    def size(self) -> os.terminal_size:
        """Output dimensions, falling back to 80 columns and 24 rows."""
        try:
            return os.get_terminal_size(self.output.fileno())
        except (AttributeError, OSError, ValueError):
            return shutil.get_terminal_size((80, 24))

    def _enable_windows_ansi(self) -> bool:
        import ctypes
        from ctypes import wintypes
        import msvcrt

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetConsoleMode.restype = wintypes.BOOL
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.SetConsoleMode.restype = wintypes.BOOL
        try:
            handle = msvcrt.get_osfhandle(self.output.fileno())
        except (AttributeError, OSError, ValueError):
            return False
        mode = wintypes.DWORD()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if not kernel.SetConsoleMode(handle, mode.value | 0x0004):
            return False
        self._windows_mode = (kernel, handle, mode.value)
        return True

    def __enter__(self) -> Terminal:
        self._last_frame = None
        self._last_size = None
        is_tty = self.output.isatty()
        detected = is_tty and os.environ.get("TERM", "") != "dumb"
        try:
            if detected and os.name == "nt":
                detected = self._enable_windows_ansi()
            self.ansi = detected if self._ansi_option is None else self._ansi_option
            self.color = self.ansi and ("NO_COLOR" not in os.environ if self._color_option is None else self._color_option)
            self.reader.__enter__()
            if self.ansi:
                self._write(("\033[?1049h" if self.alternate_screen else "") + "\033[?25l")
            return self
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        try:
            self.reader.__exit__(exc_type, exc_value, traceback)
        finally:
            try:
                if self.ansi:
                    self._write("\033[0m\033[?25h" + ("\033[?1049l" if self.alternate_screen else "\n"))
            finally:
                if self._windows_mode is not None:
                    kernel, handle, mode = self._windows_mode
                    kernel.SetConsoleMode(handle, mode)
                    self._windows_mode = None

    def _write(self, text: str) -> None:
        # Legacy Windows code pages may not represent a custom pointer. Keep
        # the application usable by replacing only unencodable characters.
        encoding = self.output.encoding or "utf-8"
        self.output.write(text.encode(encoding, "replace").decode(encoding))
        self.output.flush()

    def draw(self, frame: str, *, force: bool = False) -> bool:
        """Write a changed frame in one operation; return whether it was written."""
        if not self.color:
            frame = strip_ansi(frame)
        size = self.size
        if not force and frame == self._last_frame and size == self._last_size:
            return False
        self._write("\033[H\033[J" + frame if self.ansi else frame + "\n")
        self._last_frame, self._last_size = frame, size
        return True

    def read_key(self, timeout: float | None = None) -> str | None:
        """Read a named key or Unicode character, returning None on timeout."""
        return self.reader.read(timeout)
