"""Components: UI descriptions with persistent state owned by the app.

A component is rebuilt by a page generator. Its state survives rebuilding by
identity: an explicit ``key``, or its position and type within the page. Give
dynamic/reordered components explicit keys. Keys only need to be unique within
one page. An action is a zero-argument synchronous callable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Hashable, Iterable, Mapping

from .style import Style

Action = Callable[[], Any]
StateRegistry = dict[Hashable, dict[str, Any]]


@dataclass(frozen=True)
class InputResult:
    """An input response: consumed stops propagation; changed requests a frame.

    ``action`` is executed by the application after dispatch. Components must
    not execute actions during rendering. A state-only change need not rebuild
    the page; an action automatically invalidates the page description.
    """

    consumed: bool = False
    changed: bool = False
    action: Action | None = None


class Component:
    """Extension point for custom components.

    Implement ``render`` to return text. Interactive components set
    ``focusable = True`` and implement ``on_key``. Use ``state(registry)`` for
    persistent local state, never instance fields that must survive a rebuild.
    ``paint`` additionally receives focus and may customize its appearance.
    """

    focusable = False
    refresh_interval: float | None = None

    def __init__(self, key: str | None = None) -> None:
        if key is not None and (not isinstance(key, str) or not key):
            raise ValueError("Component key must be a nonempty string or None.")
        self._key = key
        self._identity: Hashable = key if key is not None else object()

    @property
    def key(self) -> str | None:
        """Stable explicit identity; construct a new component to change it."""
        return self._key

    def state(self, registry: StateRegistry) -> dict[str, Any]:
        """Return this component's state within the current page's registry."""
        return registry.setdefault(self._identity, {})

    _get_state = state

    def render(self, state_registry: StateRegistry) -> str:
        """Return a text fragment without writing to the terminal."""
        raise NotImplementedError

    def paint(self, state_registry: StateRegistry, *, focused: bool) -> str:
        """Return the fragment for a frame; override to indicate focus."""
        return self.render(state_registry)

    def on_key(self, key: str, state_registry: StateRegistry) -> InputResult:
        """Handle a key while focused; adapt legacy handle_input overrides."""
        action = self.handle_input(key, state_registry)
        return InputResult(consumed=action is not None, action=action)

    def handle_input(self, user_input: str, state_registry: StateRegistry) -> Action | None:
        """Legacy input hook. New components should return InputResult in on_key."""
        return None


_Component = Component


class Text(Component):
    """Static text, optionally styled. Multiline strings are preserved."""

    def __init__(self, text: str, *, style: Style | None = None, key: str | None = None) -> None:
        super().__init__(key)
        self.text = text
        self.style = style or Style()

    def render(self, state_registry: StateRegistry) -> str:
        """Return styled text; this component never receives focus."""
        return self.style(self.text)


@dataclass(frozen=True)
class MenuItem:
    """A menu entry with an action, optional stable key and enabled flag.

    Stable item keys preserve selection when entries move. Disabled entries are
    visible but skipped by navigation and cannot be activated.
    """

    text: str
    action: Action | None = None
    key: str | None = None
    enabled: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("MenuItem.text must be a string.")
        if self.action is not None and not callable(self.action):
            raise TypeError("MenuItem.action must be callable or None.")
        if self.key is not None and (not isinstance(self.key, str) or not self.key):
            raise ValueError("MenuItem.key must be a nonempty string or None.")


class Menu(Component):
    """A keyboard menu with useful defaults and optional customization.

    Simple usage::

        Menu([MenuItem("Hello", say_hello), MenuItem("Exit", app.stop)])

    ``Menu(key="main", choices=[...])`` and the old ``Menu("main", [...])``
    remain supported. A mapping ``Menu({"Hello": say_hello})`` is shorthand.
    Up/down and w/s move, Enter/Space activate, Home/End jump. Override the
    command-to-keys mapping with ``bindings={"next": ("j", "down")}``.
    ``wrap`` controls navigation at the ends; ``height`` adds a scrolling
    viewport. Empty and fully disabled menus are valid and cannot take focus.
    """

    DEFAULT_BINDINGS = {
        "previous": ("up", "w"), "next": ("down", "s"),
        "activate": ("enter", "space"), "first": ("home",), "last": ("end",),
    }

    def __init__(
        self,
        items: Iterable[MenuItem] | Mapping[str, Action] | str | None = None,
        choices: Iterable[MenuItem] | None = None,
        *,
        key: str | None = None,
        selected_style: Style | None = None,
        unselected_style: Style | None = None,
        disabled_style: Style | None = None,
        inactive_style: Style | None = None,
        pointer: str = "-> ",
        unselected_prefix: str = "   ",
        wrap: bool = True,
        height: int | None = None,
        initial_index: int = 0,
        empty_text: str = "(empty)",
        bindings: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        if isinstance(items, str):
            if key is not None:
                raise TypeError("Pass a menu key either positionally or by keyword.")
            key, items = items, None
        if items is not None and choices is not None:
            raise TypeError("Pass items or choices, not both.")
        super().__init__(key)
        source = choices if choices is not None else items
        if isinstance(source, Mapping):
            source = [MenuItem(label, action) for label, action in source.items()]
        self.choices = tuple(source) if source is not None else ()
        if not all(isinstance(item, MenuItem) for item in self.choices):
            raise TypeError("Menu entries must be MenuItem instances.")
        item_keys = [item.key for item in self.choices if item.key is not None]
        if len(item_keys) != len(set(item_keys)):
            raise ValueError("Menu item keys must be unique within a menu.")
        if height is not None and (type(height) is not int or height < 1):
            raise ValueError("Menu height must be a positive integer or None.")
        if type(initial_index) is not int or initial_index < 0:
            raise ValueError("initial_index must be a nonnegative integer.")
        self.selected_style = selected_style or Style(bg="blue")
        self.unselected_style = unselected_style or Style()
        self.disabled_style = disabled_style or Style(dim=True)
        self.inactive_style = inactive_style or Style(dim=True)
        self.pointer, self.unselected_prefix = pointer, unselected_prefix
        self.wrap, self.height = wrap, height
        self.initial_index, self.empty_text = initial_index, empty_text
        commands = dict(self.DEFAULT_BINDINGS)
        for command, keys in (bindings or {}).items():
            if command not in commands:
                raise ValueError(f"Unknown menu command: {command!r}")
            commands[command] = (keys,) if isinstance(keys, str) else tuple(keys)
        self._bindings: dict[str, str] = {}
        for command, keys in commands.items():
            for name in keys:
                if not isinstance(name, str) or not name:
                    raise ValueError("Menu bindings must contain nonempty key names.")
                if name in ("tab", "shift+tab", "ctrl+c"):
                    raise ValueError(f"{name!r} is reserved by the runtime.")
                if name in self._bindings:
                    raise ValueError(f"Menu key {name!r} is assigned to multiple commands.")
                self._bindings[name] = command

    @property
    def focusable(self) -> bool:
        """Whether at least one enabled entry can receive keyboard input."""
        return any(item.enabled for item in self.choices)

    def _selection(self, registry: StateRegistry) -> tuple[dict[str, Any], int | None]:
        state = self.state(registry)
        enabled = [i for i, item in enumerate(self.choices) if item.enabled]
        selected = state.get("selected", self.initial_index)
        selected_key = state.get("selected_key")
        if selected_key is not None:
            selected = next((i for i in enabled if self.choices[i].key == selected_key), selected)
        if not enabled:
            selected = None
        elif selected not in enabled:
            selected = min(enabled, key=lambda i: abs(i - (selected or 0)))
        state["selected"] = selected
        state["selected_key"] = self.choices[selected].key if selected is not None else None
        return state, selected

    def render(self, state_registry: StateRegistry) -> str:
        """Render as focused, useful when rendering a menu independently."""
        return self.paint(state_registry, focused=True)

    def paint(self, state_registry: StateRegistry, *, focused: bool) -> str:
        """Render a bounded viewport and indicate selection only when focused."""
        state, selected = self._selection(state_registry)
        if not self.choices:
            return self.empty_text
        height = self.height or len(self.choices)
        offset = min(state.get("offset", 0), max(0, len(self.choices) - height))
        if selected is not None:
            offset = min(offset, selected)
            offset = max(offset, selected - height + 1)
        state["offset"] = offset
        lines = []
        for i in range(offset, min(len(self.choices), offset + height)):
            item = self.choices[i]
            active = i == selected and focused
            prefix = self.pointer if active else self.unselected_prefix
            style = (self.disabled_style if not item.enabled else self.selected_style if active
                     else self.inactive_style if not focused else self.unselected_style)
            lines.append(style(prefix + item.text))
        return "\n".join(lines)

    def on_key(self, key: str, state_registry: StateRegistry) -> InputResult:
        """Move selection or return an action; never execute callbacks here."""
        command = self._bindings.get(key)
        state, selected = self._selection(state_registry)
        if command is None or selected is None:
            return InputResult()
        if command == "activate":
            return InputResult(consumed=True, action=self.choices[selected].action)
        enabled = [i for i, item in enumerate(self.choices) if item.enabled]
        position = enabled.index(selected)
        if command == "first":
            position = 0
        elif command == "last":
            position = len(enabled) - 1
        else:
            position += -1 if command == "previous" else 1
            position = position % len(enabled) if self.wrap else max(0, min(position, len(enabled) - 1))
        new_selected = enabled[position]
        state["selected"] = new_selected
        state["selected_key"] = self.choices[new_selected].key
        return InputResult(consumed=True, changed=new_selected != selected)

    def handle_input(self, user_input: str, state_registry: StateRegistry) -> Action | None:
        """Compatibility hook returning only the action part of an input result."""
        return self.on_key(user_input, state_registry).action
