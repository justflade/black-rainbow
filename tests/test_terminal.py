"""Terminal capability, parser and cleanup tests using stdlib only."""

from dataclasses import FrozenInstanceError
import io
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from black_rainbow import Style, Terminal, strip_ansi
from black_rainbow.utils import KeyReader


class KeyReaderTests(unittest.TestCase):
    def test_unicode_case_and_control_keys(self):
        with KeyReader(io.StringIO("ЖA \t\r\x7f\x03")) as reader:
            self.assertEqual([reader.read() for _ in range(7)],
                             ["Ж", "A", "space", "tab", "enter", "backspace", "ctrl+c"])
            with self.assertRaises(EOFError):
                reader.read()

    def test_ansi_and_modified_key_sequences(self):
        cases = {"\x1b[A": "up", "\x1b[B": "down", "\x1bOC": "right",
                 "\x1b[D": "left", "\x1b[Z": "shift+tab", "\x1b[3~": "delete",
                 "\x1b[1;5A": "ctrl+up", "\x1b[15~": "f5", "\x1bx": "alt+x"}
        for sequence, expected in cases.items():
            with self.subTest(sequence=sequence), KeyReader(io.StringIO(sequence)) as reader:
                self.assertEqual(reader.read(), expected)

    def test_bare_escape_uses_bounded_timeout(self):
        reader = KeyReader(io.StringIO())
        with patch.object(reader, "_read_char", side_effect=["\x1b", None]) as read:
            self.assertEqual(reader.read(0.1), "esc")
            self.assertEqual(read.call_args.args, (reader.escape_delay,))

    def test_nonfinite_timeouts_are_rejected_before_reading(self):
        for invalid in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "escape_delay must be finite"):
                    KeyReader(io.StringIO(), escape_delay=invalid)
                reader = KeyReader(io.StringIO())
                with self.assertRaisesRegex(ValueError, "timeout must be finite"):
                    reader.read(invalid)

    def test_malformed_sequence_and_eof_do_not_hang(self):
        for sequence, expected in (("\x1b", "esc"), ("\x1b[123", "unknown"),
                                   ("\x1b[" + "1" * 100, "unknown")):
            with self.subTest(sequence=sequence), KeyReader(io.StringIO(sequence)) as reader:
                self.assertEqual(reader.read(), expected)

    def test_windows_extended_keys_use_both_prefixes(self):
        for prefix in ("\x00", "\xe0"):
            with self.subTest(prefix=prefix):
                reader = KeyReader(io.StringIO())
                reader._windows_console = True
                console = SimpleNamespace(kbhit=lambda: True, getwch=Mock(side_effect=[prefix, "H"]))
                with patch.dict(sys.modules, {"msvcrt": console}):
                    self.assertEqual(reader.read(), "up")

    def test_windows_arrow_scan_code_does_not_require_another_console_event(self):
        for prefix in ("\x00", "\xe0"):
            for code, expected in (("H", "up"), ("P", "down"), ("K", "left"), ("M", "right")):
                with self.subTest(prefix=prefix, key=expected):
                    reader = KeyReader(io.StringIO())
                    reader._windows_console = True
                    # Only the prefix's console event is visible to kbhit.
                    # The second getwch reads the CRT's internal buffer.
                    console = SimpleNamespace(
                        kbhit=Mock(side_effect=[True, False]),
                        getwch=Mock(side_effect=[prefix, code]),
                    )
                    with patch.dict(sys.modules, {"msvcrt": console}):
                        self.assertEqual(reader.read(0), expected)
                        self.assertEqual(console.kbhit.call_count, 1)
                        self.assertEqual(console.getwch.call_count, 2)
                        self.assertIsNone(reader.read(0))

    def test_windows_surrogate_pair_becomes_one_character(self):
        reader = KeyReader(io.StringIO())
        reader._windows_console = True
        console = SimpleNamespace(kbhit=lambda: True, getwch=Mock(side_effect=["\ud83d", "\ude00"]))
        with patch.dict(sys.modules, {"msvcrt": console}):
            self.assertIsNone(reader.read())
            self.assertEqual(reader.read(), "😀")

    def test_posix_decoder_preserves_partial_unicode_and_restores_mode(self):
        stream = Mock(encoding="utf-8")
        stream.fileno.return_value = 42
        stream.isatty.return_value = True
        settings = ["original"]
        termios = SimpleNamespace(tcgetattr=Mock(return_value=settings), tcsetattr=Mock(), TCSANOW=0)
        tty = SimpleNamespace(setcbreak=Mock())
        select = SimpleNamespace(select=Mock(side_effect=[([42], [], []), ([], [], []), ([42], [], [])]))
        with patch("black_rainbow.utils.os.name", "posix"), \
                patch.dict(sys.modules, {"termios": termios, "tty": tty, "select": select}), \
                patch("black_rainbow.utils.os.read", side_effect=[b"\xd0", b"\x96"]) as read:
            with KeyReader(stream) as reader:
                self.assertIsNone(reader.read(0))
                self.assertEqual(reader.read(0), "Ж")
            self.assertTrue(all(call.args == (42, 1) for call in read.call_args_list))
        tty.setcbreak.assert_called_once_with(42, 0)
        termios.tcsetattr.assert_called_once_with(42, 0, settings)

    def test_posix_mode_restored_after_exception(self):
        stream = Mock(encoding="utf-8")
        stream.fileno.return_value = 42
        stream.isatty.return_value = True
        termios = SimpleNamespace(tcgetattr=Mock(return_value=[1]), tcsetattr=Mock(), TCSANOW=0)
        with patch("black_rainbow.utils.os.name", "posix"), \
                patch.dict(sys.modules, {"termios": termios, "tty": SimpleNamespace(setcbreak=Mock())}):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                with KeyReader(stream):
                    raise RuntimeError("boom")
        termios.tcsetattr.assert_called_once_with(42, 0, [1])

    @unittest.skipUnless(os.name == "posix", "Requires a real POSIX PTY")
    def test_real_posix_pty_unicode_escape_and_restore(self):
        import pty
        import select
        import termios

        master, slave = pty.openpty()
        try:
            with os.fdopen(os.dup(slave), "r", encoding="utf-8") as stream:
                original = termios.tcgetattr(slave)
                with KeyReader(stream) as reader:
                    os.write(master, "Ж".encode())
                    self.assertEqual(reader.read(0.1), "Ж")
                    os.write(master, b"\x1b[A")
                    self.assertEqual(reader.read(0.1), "up")
                    os.write(master, b"\x1b")
                    self.assertEqual(reader.read(0.1), "esc")
                # macOS clears its transient PENDIN flag when input resumes.
                # Verify the restored line buffering before comparing settings.
                os.write(master, b"x")
                self.assertFalse(select.select([slave], [], [], 0.05)[0])
                os.write(master, b"\n")
                self.assertEqual(select.select([slave], [], [], 0.5)[0], [slave])
                self.assertEqual(os.read(slave, 2), b"x\n")
                self.assertEqual(termios.tcgetattr(slave), original)
        finally:
            os.close(master)
            os.close(slave)


class TerminalTests(unittest.TestCase):
    def test_redirected_output_is_plain_and_identical_frames_are_skipped(self):
        output = io.StringIO()
        with Terminal(io.StringIO(), output) as terminal:
            self.assertFalse(terminal.ansi)
            self.assertTrue(terminal.draw(Style(fg="red")("hello")))
            self.assertFalse(terminal.draw("hello"))
        self.assertEqual(output.getvalue(), "hello\n")

    def test_frame_can_be_retried_after_output_error(self):
        output = io.StringIO()
        with Terminal(io.StringIO(), output) as terminal:
            with patch.object(terminal, "_write", side_effect=OSError("output unavailable")):
                with self.assertRaises(OSError):
                    terminal.draw("hello")
            self.assertTrue(terminal.draw("hello"))
        self.assertEqual(output.getvalue(), "hello\n")

    def test_cursor_and_alternate_screen_restored_after_error(self):
        output = io.StringIO()
        with self.assertRaises(RuntimeError):
            with Terminal(io.StringIO(), output, ansi=True, color=False) as terminal:
                terminal.draw(Style(fg="red")("hello"))
                raise RuntimeError("boom")
        text = output.getvalue()
        self.assertTrue(text.startswith("\033[?1049h\033[?25l"))
        self.assertIn("\033[H\033[Jhello", text)
        self.assertNotIn("\033[31m", text)
        self.assertTrue(text.endswith("\033[0m\033[?25h\033[?1049l"))

    def test_no_color_keeps_cursor_control(self):
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            with Terminal(io.StringIO(), io.StringIO(), ansi=True) as terminal:
                self.assertTrue(terminal.ansi)
                self.assertFalse(terminal.color)

    def test_ascii_output_replaces_unencodable_pointer(self):
        class AsciiStream(io.StringIO):
            encoding = "ascii"

        output = AsciiStream()
        with Terminal(io.StringIO(), output, ansi=False) as terminal:
            terminal.draw("➤ item")
        self.assertEqual(output.getvalue(), "? item\n")


class StyleTests(unittest.TestCase):
    def test_immutable_named_indexed_and_rgb_styles(self):
        self.assertIn("\033[91m", Style(fg="bright_red")("text"))
        self.assertIn("\033[48;5;123m", Style(bg=123)("text"))
        self.assertIn("\033[38;2;1;2;3m", Style(fg=(1, 2, 3))("text"))
        with self.assertRaises(FrozenInstanceError):
            Style().fg = "red"

    def test_invalid_colors_fail_before_render(self):
        for color in (-1, 256, (1.1, 2, 3), (True, 2, 3), (256, 2, 3), "unknown"):
            with self.subTest(color=color), self.assertRaises(ValueError):
                Style(fg=color)
        with self.assertRaises(TypeError):
            Style(fg=True)

    def test_nested_style_restores_outer_style_and_plain_text_is_clean(self):
        text = Style(fg="red")("before " + Style(bold=True)("middle") + " after")
        self.assertIn("\033[0m\033[31m after", text)
        self.assertEqual(strip_ansi(text), "before middle after")


if __name__ == "__main__":
    unittest.main()
