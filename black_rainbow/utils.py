"""Dependency-free key input for Windows consoles, POSIX TTYs and streams.

Keys use names such as ``up``, ``enter``, ``shift+tab`` and ``ctrl+c``.
Printable Unicode characters retain their case. Escape sequences have a short
bounded wait, so pressing Escape alone never waits for another key forever.
"""

from __future__ import annotations

from collections import deque
import codecs
import math
import os
import sys
import time
from typing import TextIO

_WINDOWS_KEYS = {
    "H": "up", "P": "down", "K": "left", "M": "right",
    "G": "home", "O": "end", "R": "insert", "S": "delete",
    "I": "pageup", "Q": "pagedown", "\x0f": "shift+tab",
    **{chr(59 + i): f"f{i + 1}" for i in range(10)},
    "\x85": "f11", "\x86": "f12",
}
_CSI_KEYS = {
    "A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end",
    "Z": "shift+tab", "P": "f1", "Q": "f2", "R": "f3", "S": "f4",
    "1~": "home", "2~": "insert", "3~": "delete", "4~": "end",
    "5~": "pageup", "6~": "pagedown", "7~": "home", "8~": "end",
    "11~": "f1", "12~": "f2", "13~": "f3", "14~": "f4", "15~": "f5",
    "17~": "f6", "18~": "f7", "19~": "f8", "20~": "f9", "21~": "f10",
    "23~": "f11", "24~": "f12",
}


def _normalize_char(char: str) -> str:
    if char in ("\r", "\n"):
        return "enter"
    if char in ("\x08", "\x7f"):
        return "backspace"
    if char == "\t":
        return "tab"
    if char == " ":
        return "space"
    if char == "\x1b":
        return "esc"
    if char == "\x00":
        return "ctrl+space"
    if len(char) == 1 and 1 <= ord(char) <= 26:
        return "ctrl+" + chr(ord(char) + 96)
    return char


def _decode_sequence(sequence: str) -> str:
    if sequence in _CSI_KEYS:
        return _CSI_KEYS[sequence]
    # xterm modifier: 2=Shift, 3=Alt, 5=Ctrl; combinations use a bit mask.
    body, final = sequence[:-1], sequence[-1:]
    if ";" in body:
        number, modifier = body.rsplit(";", 1)
        base = _CSI_KEYS.get(number + final if final == "~" else final)
        if base and modifier.isdecimal() and 2 <= int(modifier) <= 8:
            mask = int(modifier) - 1
            prefix = "".join(name + "+" for bit, name in ((4, "ctrl"), (2, "alt"), (1, "shift")) if mask & bit)
            return prefix + base
    return "unknown"


class KeyReader:
    """A terminal input session; always use as a context manager.

    On POSIX a TTY is switched to cbreak and restored on exit, including when
    a callback raises. Windows uses wide-character console input. Redirected
    streams remain readable; nonselectable streams use blocking reads and
    therefore cannot guarantee timeouts. POSIX covers Linux, macOS and Termux.
    """

    def __init__(self, stream: TextIO | None = None, *, escape_delay: float = 0.035) -> None:
        if not math.isfinite(escape_delay) or escape_delay <= 0:
            raise ValueError("escape_delay must be finite and positive.")
        self.stream = stream if stream is not None else sys.stdin
        self.escape_delay = escape_delay
        self._pending: deque[str] = deque()
        self._decoder = codecs.getincrementaldecoder(self.stream.encoding or "utf-8")("replace")
        self._fd: int | None = None
        self._settings = None
        self._windows_console = False
        self._surrogate = ""

    def __enter__(self) -> KeyReader:
        try:
            self._fd = self.stream.fileno()
        except (AttributeError, OSError, ValueError):
            self._fd = None
        self._windows_console = os.name == "nt" and self._fd == 0 and self.stream.isatty()
        if os.name == "posix" and self._fd is not None and self.stream.isatty():
            import termios
            import tty

            self._settings = termios.tcgetattr(self._fd)
            try:
                tty.setcbreak(self._fd, termios.TCSANOW)
            except BaseException:
                termios.tcsetattr(self._fd, termios.TCSANOW, self._settings)
                self._settings = None
                raise
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if self._settings is not None:
            import termios

            termios.tcsetattr(self._fd, termios.TCSANOW, self._settings)
            self._settings = None

    def _read_char(self, timeout: float | None) -> str | None:
        if self._pending:
            return self._pending.popleft()
        if self._windows_console:
            import msvcrt

            deadline = None if timeout is None else time.monotonic() + timeout
            while not msvcrt.kbhit():
                if deadline is not None and time.monotonic() >= deadline:
                    return None
                time.sleep(0.005)
            return msvcrt.getwch()
        if os.name == "posix" and self._fd is not None:
            import select

            deadline = None if timeout is None else time.monotonic() + timeout
            while True:
                remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
                if not select.select([self._fd], [], [], remaining)[0]:
                    return None
                # Do not read ahead: the single-key convenience function may
                # close this reader immediately after returning a character.
                data = os.read(self._fd, 1)
                if not data:
                    tail = self._decoder.decode(b"", final=True)
                    if not tail:
                        raise EOFError
                    self._pending.extend(tail)
                else:
                    self._pending.extend(self._decoder.decode(data))
                if self._pending:
                    return self._pending.popleft()
        char = self.stream.read(1)
        if not char:
            raise EOFError
        return char

    def read(self, timeout: float | None = None) -> str | None:
        """Return a key, None on timeout, or raise EOFError at end of input.

        Escape-sequence completion can add up to ``escape_delay`` to timeout.
        Ctrl+C is returned as a key when available; the OS may instead raise
        KeyboardInterrupt, which applications should also handle.
        """
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError("timeout must be finite and nonnegative, or None.")
        char = self._read_char(timeout)
        if char is None:
            return None
        if self._windows_console and char in ("\x00", "\xe0"):
            import msvcrt

            # The CRT has already buffered the scan code after this prefix.
            # kbhit() only checks console events and may report False until
            # another physical key arrives. Read the buffered code directly.
            code = msvcrt.getwch()
            return _WINDOWS_KEYS.get(code, "unknown")
        if self._windows_console and (self._surrogate or 0xD800 <= ord(char) <= 0xDBFF):
            if self._surrogate:
                char, self._surrogate = self._surrogate + char, ""
                char = char.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            else:
                self._surrogate = char
                return None
        if char != "\x1b":
            return _normalize_char(char)
        deadline = time.monotonic() + self.escape_delay
        try:
            following = self._read_char(self.escape_delay)
        except EOFError:
            return "esc"
        if following is None:
            return "esc"
        if following not in ("[", "O"):
            return "alt+" + _normalize_char(following)
        sequence = ""
        while len(sequence) < 32:
            try:
                char = self._read_char(max(0.0, deadline - time.monotonic()))
            except EOFError:
                return "unknown"
            if char is None:
                return "unknown"
            sequence += char
            if "@" <= char <= "~":
                return _decode_sequence(sequence)
        return "unknown"


def wait_for_key(timeout: float | None = None) -> str | None:
    """Read one key in a temporary input session; prefer KeyReader in a loop.

    Arrow keys return ``up/down/left/right``, not letters. Printable Unicode is
    preserved. Raises KeyboardInterrupt for Ctrl+C and EOFError at end of input.
    """
    with KeyReader() as reader:
        key = reader.read(timeout)
        if key == "ctrl+c":
            raise KeyboardInterrupt
        return key
