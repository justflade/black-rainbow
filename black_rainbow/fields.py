"""Single-line Unicode input and search widgets, with no external dependencies."""

from __future__ import annotations

from functools import partial
from inspect import isawaitable, iscoroutinefunction
from typing import Any, Callable

from .bindings import Binding
from .style import Style
from .ui import Action, Component, InputResult, StateRegistry


class Input(Component):
    """An editable single-line field with validation and persistent cursor state.

    Simple form::

        Input('Buy milk', label='Title', required=True, on_submit=save_title)

    Live application data::

        Input(bind=storage.bind('name'), on_change=update_preview)

    A plain ``value`` is initial text; use ``bind`` for two-way synchronization.
    Enter validates and calls on_submit(text). Escape calls on_cancel(), or
    propagates to navigation when omitted. Callbacks run on the UI thread.
    All printable keys are consumed while focused, including app shortcuts.

    Left/Right, Home/End move the caret. Ctrl+A selects all; Shift+arrows extend
    selection when the terminal reports modifiers. Backspace/Delete remove text.
    Ctrl+U clears, Ctrl+K deletes to the end and Ctrl+W deletes the previous word.
    Editing uses Unicode code points; complex grapheme clusters are not grouped.
    """

    focusable = True

    def __init__(
        self, value: str | None = None, *, key: str | None = None,
        bind: Binding[str] | None = None, label: str = "", placeholder: str = "",
        on_change: Callable[[str], Any] | None = None,
        on_submit: Callable[[str], Any] | None = None, on_cancel: Action | None = None,
        validate: Callable[[str], str | None] | None = None, required: bool = False,
        max_length: int = 256, width: int = 40, style: Style | None = None,
    ) -> None:
        super().__init__(key)
        if bind is not None and value is not None:
            raise TypeError("Use value or bind, not both.")
        if type(max_length) is not int or max_length < 1:
            raise ValueError("max_length must be a positive integer.")
        if type(width) is not int or width < 3:
            raise ValueError("width must be an integer of at least 3.")
        if validate is not None and (not callable(validate) or iscoroutinefunction(validate)):
            raise TypeError("Input validator must be a synchronous callable.")
        initial = bind.value if bind is not None else ("" if value is None else value)
        if not isinstance(initial, str) or (initial and not initial.isprintable()):
            raise ValueError("Input text must be a printable single-line string.")
        if len(initial) > max_length:
            raise ValueError("Initial text exceeds max_length.")
        self.initial, self.binding = initial, bind
        self.label, self.placeholder = label, placeholder
        self.on_change, self.on_submit, self.on_cancel = on_change, on_submit, on_cancel
        self.validate, self.required = validate, required
        self.max_length, self.width, self.style = max_length, width, style or Style(bold=True)

    def _editor(self, registry: StateRegistry) -> dict[str, Any]:
        state = self.state(registry)
        state.setdefault("text", self.initial)
        state.setdefault("cursor", len(state["text"]))
        state.setdefault("anchor", None)
        state.setdefault("error", "")
        value = self.binding.value if self.binding is not None else state["text"]
        if value != state["text"]:
            if not isinstance(value, str) or len(value) > self.max_length or (value and not value.isprintable()):
                raise ValueError("Bound input text must fit max_length and be printable.")
            state.update(text=value, cursor=min(state["cursor"], len(value)), anchor=None, error="")
        return state

    def render(self, state_registry: StateRegistry) -> str:
        """Render the field without focus; never write to the terminal."""
        return self.paint(state_registry, focused=False)

    def paint(self, state_registry: StateRegistry, *, focused: bool) -> str:
        """Render a horizontal viewport with a visible caret and validation error.

        Width counts code points, not terminal cells. Selected text is reversed
        on ANSI terminals; the caret also remains visible in plain output.
        """
        state = self._editor(state_registry)
        text, cursor = state["text"], state["cursor"]
        if focused and not text:
            content = "|"
            if self.placeholder:
                content += Style(dim=True)(self.placeholder[:self.width - 1])
        elif focused:
            anchor = state["anchor"]
            low, high = sorted((cursor, anchor)) if anchor is not None else (cursor, cursor)
            start = max(0, cursor - self.width + 2)
            stop = min(len(text), start + self.width - 1)
            chars = []
            for index in range(start, stop + 1):
                if index == cursor:
                    chars.append("|")
                if index < stop:
                    char = text[index]
                    chars.append(Style(reverse=True)(char) if low <= index < high else char)
            content = "".join(chars)
        else:
            content = text[:self.width] or self.placeholder[:self.width]
        prefix = f"{self.label}: " if self.label else ""
        line = f"{prefix}[{content}]"
        line = self.style(line) if focused else Style(dim=True)(line)
        return line + ("\n" + Style(fg="red")(state["error"]) if state["error"] else "")

    def _commit(self, value: str) -> Any:
        if self.binding is not None:
            self.binding.value = value
        if self.on_change is not None:
            return self.on_change(value)
        return None

    def on_key(self, key: str, state_registry: StateRegistry) -> InputResult:
        """Edit local state, or return a UI action for binding/submission changes."""
        state = self._editor(state_registry)
        text, cursor, anchor = state["text"], state["cursor"], state["anchor"]
        if key == "esc":
            return InputResult(consumed=self.on_cancel is not None, action=self.on_cancel)
        if key == "enter":
            error = None
            if self.required and not text.strip():
                error = "This field is required."
            elif self.validate is not None:
                error = self.validate(text)
                if isawaitable(error) and hasattr(error, "close"):
                    error.close()
                if error is not None and not isinstance(error, str):
                    raise TypeError("Input validator must return an error string or None.")
            state["error"] = error or ""
            return InputResult(consumed=True, changed=True,
                               action=partial(self.on_submit, text) if not error and self.on_submit else None)
        if key == "ctrl+a":
            state.update(anchor=0, cursor=len(text))
            return InputResult(consumed=True, changed=True)
        if key in ("left", "right", "home", "end", "shift+left", "shift+right", "shift+home", "shift+end"):
            selecting = key.startswith("shift+")
            move = key.removeprefix("shift+")
            if selecting and anchor is None:
                anchor = cursor
            if move == "home":
                position = 0
            elif move == "end":
                position = len(text)
            elif not selecting and anchor is not None:
                position = min(cursor, anchor) if move == "left" else max(cursor, anchor)
            else:
                position = max(0, min(len(text), cursor + (-1 if move == "left" else 1)))
            state.update(cursor=position, anchor=anchor if selecting else None)
            return InputResult(consumed=True, changed=True)
        low, high = sorted((cursor, anchor)) if anchor is not None else (cursor, cursor)
        if key in ("backspace", "delete", "ctrl+u", "ctrl+k", "ctrl+w"):
            if key == "ctrl+u":
                low, high = 0, len(text)
            elif low == high:
                if key == "backspace":
                    low = max(0, low - 1)
                elif key == "delete":
                    high = min(len(text), high + 1)
                elif key == "ctrl+k":
                    high = len(text)
                else:
                    while low and text[low - 1].isspace():
                        low -= 1
                    while low and not text[low - 1].isspace():
                        low -= 1
            value, position = text[:low] + text[high:], low
        elif key == "space" or len(key) == 1 and key.isprintable():
            char = " " if key == "space" else key
            if len(text) - (high - low) >= self.max_length:
                return InputResult(consumed=True)
            value, position = text[:low] + char + text[high:], low + 1
        else:
            return InputResult(consumed=True)
        state.update(text=value, cursor=position, anchor=None, error="")
        action = partial(self._commit, value) if value != text and (self.binding or self.on_change) else None
        return InputResult(consumed=True, changed=True, action=action)


class Search(Input):
    """Input configured for live search; supply ``bind=storage.bind('query')``.

    Filtering remains ordinary Python (``query.casefold() in title.casefold()``).
    Down submits just like Enter, convenient when returning focus to results.
    No field subclass or editing machinery is needed in application code.
    """

    def __init__(self, value: str | None = None, **options: Any) -> None:
        options.setdefault("label", "Search")
        options.setdefault("placeholder", "type to search")
        options.setdefault("max_length", 64)
        super().__init__(value, **options)

    def on_key(self, key: str, state_registry: StateRegistry) -> InputResult:
        """Support Down to finish editing without consuming the next menu key."""
        return super().on_key("enter" if key == "down" else key, state_registry)
