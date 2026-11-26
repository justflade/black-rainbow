"""Behavioral regression tests; no terminal or third-party runner required."""

from __future__ import annotations

import os
import threading
import time
import unittest
from unittest.mock import patch

from black_rainbow import (
    BlackRainbow, Component, InputResult, Menu, MenuItem, Navigator,
    Page, Storage, Text, strip_ansi,
)


class FakeTerminal:
    """A deterministic terminal boundary, not a replacement for app behavior."""

    size = os.terminal_size((80, 24))

    def __init__(self, keys=(), *, on_read=None):
        self.keys = iter(keys)
        self.frames = []
        self.exited = False
        self.on_read = on_read

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.exited = True

    def draw(self, frame, **kwargs):
        self.frames.append(strip_ansi(frame))

    def read_key(self, timeout=None):
        if self.on_read:
            self.on_read(timeout)
        try:
            key = next(self.keys)
        except StopIteration:
            raise EOFError
        if isinstance(key, BaseException):
            raise key
        return key


class ApplicationTests(unittest.TestCase):
    def test_only_focused_menu_receives_input(self):
        app, hits = BlackRainbow(), []

        @app.page("/")
        def home():
            return Page(
                Menu({"one": lambda: hits.append(1)}, key="one"),
                Menu({"two": lambda: hits.append(2)}, key="two"),
            )

        app.dispatch("enter")
        self.assertEqual(hits, [1])
        app.dispatch("tab")
        app.dispatch("enter")
        self.assertEqual(hits, [1, 2])
        app.dispatch("shift+tab")
        self.assertEqual(app.focused.key, "one")

    def test_focus_skips_empty_and_disabled_menus(self):
        app = BlackRainbow()

        @app.page("/")
        def home():
            return Page(Menu(), Menu([MenuItem("off", enabled=False)]), Menu({"ok": None}, key="ok"))

        self.assertEqual(app.focused.key, "ok")
        app.dispatch("tab")
        self.assertEqual(app.focused.key, "ok")

    def test_generators_rebuild_after_actions_not_selection_or_unknown_keys(self):
        app, builds = BlackRainbow(), []

        @app.page("/")
        def home():
            builds.append(1)
            return Page(Menu({"one": lambda: None, "two": lambda: None}))

        app.render()
        app.dispatch("down")
        self.assertFalse(app.dispatch("?"))
        app.render()
        self.assertEqual(len(builds), 1)
        app.dispatch("enter")
        app.render()
        self.assertEqual(len(builds), 2)
        self.assertIn("-> two", strip_ansi(app.render()))

    def test_state_and_focus_survive_back_and_are_route_local(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page(Menu({"a": None, "b": None}, key="same")))
        app.page("/other")(lambda: Page(Menu({"x": None, "y": None}, key="same")))
        app.dispatch("down")
        app.navigator.go("/other")
        self.assertIn("-> x", strip_ansi(app.render()))
        app.dispatch("esc")
        self.assertIn("-> b", strip_ansi(app.render()))
        self.assertFalse(app.dispatch("esc"))

    def test_typed_dependencies_with_arbitrary_names_and_positional_defaults(self):
        app, received = BlackRainbow(), []

        @app.page("/")
        def home(n: Navigator, unused=17, /, data: Storage = None, owner: BlackRainbow = None):
            received.append((n, unused, data, owner))
            return Page()

        app.build_page()
        self.assertEqual(received, [(app.navigator, 17, app.storage, app)])

    def test_legacy_named_dependencies(self):
        app = BlackRainbow({"value": 1})
        app.page("/")(lambda storage, navigator: Page(Text(str(storage["value"]))))
        self.assertEqual(app.render(), "1")

    def test_duplicate_and_invalid_generators_fail_early(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page())
        with self.assertRaises(ValueError):
            app.page("/")(lambda: Page())
        with self.assertRaises(TypeError):
            app.page("/bad")(lambda unknown: Page())
        with self.assertRaises(ValueError):
            app.page("bad")

    def test_wrong_return_type(self):
        app = BlackRainbow()
        app.page("/")(lambda: "oops")
        with self.assertRaisesRegex(TypeError, "must return Page"):
            app.render()

    def test_duplicate_component_keys_and_instances(self):
        with self.assertRaises(ValueError):
            Page(Menu(key="same"), Menu(key="same"))
        component = Text("test")
        with self.assertRaises(ValueError):
            Page(component, component)
        with self.assertRaises(TypeError):
            Page("not a component")

    def test_removed_components_release_state_and_focus(self):
        app = BlackRainbow({"show": True})

        @app.page("/")
        def home(data: Storage):
            return Page(Menu({"a": None, "b": None}, key="dynamic")) if data["show"] else Page()

        app.dispatch("down")
        app.storage["show"] = False
        app.refresh()
        self.assertIsNone(app.focused)
        app.storage["show"] = True
        app.refresh()
        self.assertIn("-> a", strip_ansi(app.render()))

    def test_reset_state(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page(Menu({"a": None, "b": None})))
        app.dispatch("down")
        app.reset_state()
        self.assertIn("-> a", strip_ansi(app.render()))

    def test_shared_component_has_independent_identity_on_each_page(self):
        app = BlackRainbow()
        shared = Menu({"a": None, "b": None})
        first = Page(shared)
        second = Page(Text("heading"), shared)
        app.page("/")(lambda: first)
        app.page("/other")(lambda: second)
        app.dispatch("down")
        app.navigator.go("/other")
        self.assertIn("-> a", strip_ansi(app.render()))
        app.navigator.back()
        self.assertIn("-> b", strip_ansi(app.render()))

    def test_page_binding_precedes_app_binding_and_component_precedes_both(self):
        app, hits = BlackRainbow(), []
        app.bind("x", lambda: hits.append("app"))
        app.bind("enter", lambda: hits.append("global enter"))
        app.page("/")(lambda: Page(Menu({"item": lambda: hits.append("item")}),
                                    bindings={"x": lambda: hits.append("page")}))
        app.dispatch("x")
        app.dispatch("enter")
        self.assertEqual(hits, ["page", "item"])

    def test_custom_component_receives_unicode_and_consumes_without_action(self):
        app, keys = BlackRainbow(), []

        class Editor(Component):
            focusable = True

            def render(self, state_registry):
                return "editor"

            def on_key(self, key, state_registry):
                keys.append(key)
                return InputResult(consumed=True)

        app.page("/")(lambda: Page(Editor()))
        app.bind("Ж", lambda: self.fail("Consumed input leaked"))
        app.dispatch("Ж")
        self.assertEqual(keys, ["Ж"])

    def test_replace_navigation_and_invalid_target(self):
        app = BlackRainbow()
        for path in ("/", "/one", "/two"):
            app.page(path)(lambda: Page())
        app.navigator.go("/one")
        app.navigator.go("/two", replace=True)
        self.assertEqual(app.navigator.history, ("/", "/two"))
        with self.assertRaises(ValueError):
            app.navigator.go("/missing")
        self.assertEqual(app.current_path, "/two")

    def test_graceful_stop_and_exception_cleanup(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page(Menu({"exit": lambda: app.stop(7)})))
        terminal = FakeTerminal(["enter"])
        self.assertEqual(app.run(terminal=terminal), 7)
        self.assertTrue(terminal.exited)
        self.assertFalse(app.is_running)

        def fail():
            raise RuntimeError("callback failed")

        app.bind("x", fail)
        terminal = FakeTerminal(["x"])
        with self.assertRaisesRegex(RuntimeError, "callback failed"):
            app.run(terminal=terminal)
        self.assertTrue(terminal.exited)

    def test_eof_and_interrupt_restore_session(self):
        for keys in ([], ["ctrl+c"], [KeyboardInterrupt()]):
            app = BlackRainbow()
            app.page("/")(lambda: Page())
            terminal = FakeTerminal(keys)
            self.assertEqual(app.run(terminal=terminal), 0)
            self.assertTrue(terminal.exited)

    def test_unchanged_input_does_not_redraw(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page(Text("hello")))
        terminal = FakeTerminal(["?", None, "!"])
        app.run(terminal=terminal)
        self.assertEqual(terminal.frames, ["hello"])

    def test_async_actions_and_generators_are_rejected(self):
        app = BlackRainbow()

        async def asynchronous():
            return Page()

        with self.assertRaises(TypeError):
            app.page("/")(asynchronous)
        with self.assertRaises(TypeError):
            app.bind("x", asynchronous)
        app.page("/")(lambda: Page())
        app.bind("x", lambda: asynchronous())
        with self.assertRaisesRegex(TypeError, "synchronous"):
            app.dispatch("x")

    def test_reserved_bindings_are_rejected(self):
        for key in ("tab", "shift+tab", "ctrl+c"):
            with self.assertRaises(ValueError):
                BlackRainbow(bindings={key: lambda: None})
            with self.assertRaises(ValueError):
                Page(bindings={key: lambda: None})


class SchedulingTests(unittest.TestCase):
    def test_timers_run_without_keyboard_and_can_cancel_themselves(self):
        app, ticks = BlackRainbow(), []
        app.page("/")(lambda: Page(Text(str(len(ticks)))))
        clock = [0.0]

        def tick():
            ticks.append(1)
            if len(ticks) == 3:
                timer.cancel()
                app.stop()

        with patch("black_rainbow.core.time.monotonic", side_effect=lambda: clock[0]):
            timer = app.call_every(0.1, tick)
            cancelled = app.call_later(0, lambda: self.fail("Cancelled timer ran"))
            cancelled.cancel()
            terminal = FakeTerminal([None] * 30, on_read=lambda timeout: clock.__setitem__(0, clock[0] + timeout))
            app.run(terminal=terminal)
        self.assertEqual(len(ticks), 3)
        self.assertTrue(timer.cancelled)

    def test_invalid_timer_intervals(self):
        app = BlackRainbow()
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                app.call_later(value, lambda: None)
        with self.assertRaises(ValueError):
            app.call_every(0, lambda: None)

    def test_worker_delivers_result_to_ui_thread(self):
        app, threads = BlackRainbow(), []
        app.page("/")(lambda: Page())
        main_thread = threading.get_ident()

        def work():
            threads.append(threading.get_ident())
            return 42

        def result(value):
            self.assertEqual(value, 42)
            self.assertEqual(threading.get_ident(), main_thread)
            app.stop()

        app.post(lambda: app.run_worker(work, on_result=result))
        terminal = FakeTerminal([None] * 1000, on_read=lambda timeout: time.sleep(0.001))
        app.run(terminal=terminal)
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], main_thread)
        self.assertTrue(terminal.exited)

    def test_worker_errors_propagate_after_cleanup(self):
        app = BlackRainbow()
        app.page("/")(lambda: Page())

        def fail():
            raise RuntimeError("worker failed")

        app.post(lambda: app.run_worker(fail))
        terminal = FakeTerminal([None] * 1000, on_read=lambda timeout: time.sleep(0.001))
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            app.run(terminal=terminal)
        self.assertTrue(terminal.exited)

    def test_worker_requires_active_loop(self):
        with self.assertRaises(RuntimeError):
            BlackRainbow().run_worker(lambda: None)


if __name__ == "__main__":
    unittest.main()
