"""Menu state reconciliation and customization regression tests."""

from inspect import CORO_CLOSED, getcoroutinestate
import unittest

from black_rainbow import BlackRainbow, Input, Menu, MenuItem, Page, Style, strip_ansi


class MenuTests(unittest.TestCase):
    def test_old_and_new_construction(self):
        items = [MenuItem("hello")]
        for menu in (Menu(items), Menu(choices=items, key="main"), Menu("main", items),
                     Menu({"hello": None})):
            self.assertIn("-> hello", strip_ansi(menu.render({})))

    def test_selection_is_clamped_when_items_shrink(self):
        app, choices = BlackRainbow(), [MenuItem(str(i)) for i in range(3)]
        app.page("/")(lambda: Page(Menu(choices, key="menu")))
        app.dispatch("end")
        choices[:] = [MenuItem("only")]
        app.refresh()
        self.assertTrue(app.dispatch("enter"))
        self.assertIn("-> only", strip_ansi(app.render()))

    def test_item_keys_preserve_selection_when_reordered(self):
        app = BlackRainbow()
        choices = [MenuItem("A", key="a"), MenuItem("B", key="b")]
        app.page("/")(lambda: Page(Menu(choices)))
        app.dispatch("down")
        choices.reverse()
        app.refresh()
        self.assertTrue(strip_ansi(app.render()).startswith("-> B"))

    def test_selection_survives_a_temporarily_unavailable_menu(self):
        for temporary in ([], [MenuItem("B", key="b", enabled=False)]):
            with self.subTest(temporary=temporary):
                app = BlackRainbow()
                original = [MenuItem("A", key="a"), MenuItem("B", key="b")]
                choices = original.copy()
                app.page("/")(lambda: Page(Menu(choices, key="list")))
                app.dispatch("end")
                choices[:] = temporary
                app.refresh()
                self.assertIsNone(app.focused)
                app.render()
                choices[:] = [MenuItem("New", key="new"), *original]
                app.refresh()
                self.assertIn("-> B", strip_ansi(app.render()))

    def test_disabled_selected_item_moves_to_enabled_neighbor(self):
        app = BlackRainbow()
        choices = [MenuItem("A"), MenuItem("B"), MenuItem("C")]
        app.page("/")(lambda: Page(Menu(choices)))
        app.dispatch("down")
        choices[1] = MenuItem("B", enabled=False)
        app.refresh()
        frame = strip_ansi(app.render())
        self.assertNotIn("-> B", frame)
        self.assertEqual(frame.count("->"), 1)

    def test_empty_and_fully_disabled_menus(self):
        empty = Menu(empty_text="Nothing to show")
        self.assertEqual(empty.render({}), "Nothing to show")
        self.assertFalse(empty.focusable)
        disabled = Menu([MenuItem("off", lambda: self.fail("Disabled action ran"), enabled=False)])
        self.assertFalse(disabled.focusable)
        self.assertFalse(disabled.on_key("enter", {}).consumed)

    def test_skips_disabled_items_and_wrap_can_be_disabled(self):
        menu = Menu([MenuItem("A"), MenuItem("off", enabled=False), MenuItem("C")], wrap=False)
        registry = {}
        menu.on_key("down", registry)
        self.assertIn("-> C", strip_ansi(menu.render(registry)))
        self.assertFalse(menu.on_key("down", registry).changed)
        menu.on_key("home", registry)
        self.assertIn("-> A", strip_ansi(menu.render(registry)))

    def test_scroll_viewport_follows_selection(self):
        menu = Menu([MenuItem(str(i)) for i in range(10)], height=3)
        registry = {}
        menu.on_key("end", registry)
        self.assertEqual(strip_ansi(menu.render(registry)).splitlines(), ["   7", "   8", "-> 9"])
        menu.on_key("home", registry)
        self.assertEqual(strip_ansi(menu.render(registry)).splitlines(), ["-> 0", "   1", "   2"])

    def test_binding_overrides(self):
        menu = Menu({"A": None, "B": None}, bindings={"next": ("j",)})
        registry = {}
        self.assertFalse(menu.on_key("down", registry).consumed)
        self.assertTrue(menu.on_key("j", registry).changed)
        self.assertIn("-> B", strip_ansi(menu.render(registry)))

    def test_styles_are_not_shared_mutable_defaults(self):
        first, second = Menu({"A": None}), Menu({"B": None})
        self.assertIsNot(first.selected_style, second.selected_style)
        plain = Menu({"A": None}, selected_style=Style())
        self.assertNotIn("\033", plain.render({}))

    def test_invalid_configuration_fails_at_construction(self):
        for kwargs in ({"height": 0}, {"height": True}, {"initial_index": -1},
                       {"bindings": {"unknown": ("x",)}},
                       {"bindings": {"next": ("up",)}},
                       {"bindings": {"next": ("tab",)}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Menu(**kwargs)
        with self.assertRaises(ValueError):
            Menu([MenuItem("A", key="same"), MenuItem("B", key="same")])
        with self.assertRaises(TypeError):
            Menu(["not an item"])


class InputTests(unittest.TestCase):
    def test_empty_field_shows_placeholder_and_caret_within_width(self):
        field = Input(placeholder="Enter a title", width=6)
        registry = {}
        self.assertEqual(strip_ansi(field.paint(registry, focused=True)), "[|Enter]")
        field.on_key("A", registry)
        self.assertEqual(strip_ansi(field.paint(registry, focused=True)), "[A|]")

    def test_falsy_nonstring_initial_values_are_rejected(self):
        for value in (0, False, []):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "printable single-line"):
                Input(value)

    def test_invalid_validator_is_rejected_without_leaking_coroutine(self):
        async def validate(text):
            return None

        with self.assertRaisesRegex(TypeError, "synchronous callable"):
            Input(validate=validate)
        result = validate("title")
        field = Input("title", validate=lambda _: result)
        with self.assertRaisesRegex(TypeError, "error string or None"):
            field.on_key("enter", {})
        self.assertEqual(getcoroutinestate(result), CORO_CLOSED)


if __name__ == "__main__":
    unittest.main()
