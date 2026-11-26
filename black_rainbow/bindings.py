"""Explicit references connecting widgets to application data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, MutableMapping, TypeVar

T = TypeVar("T")


@dataclass
class Binding(Generic[T]):
    """A reference to one mapping entry, rather than a copy of its value.

    Usually created with ``storage.bind('query')``. Widgets read ``value`` on
    rebuild and write it from UI actions. This does not poll or observe arbitrary
    dict mutations: external changes still require ``app.refresh()``/``post``.
    Missing entries raise KeyError immediately to catch misspelled field names.
    """

    mapping: MutableMapping[str, Any]
    key: str

    def __post_init__(self) -> None:
        if self.key not in self.mapping:
            raise KeyError(self.key)

    @property
    def value(self) -> T:
        """Read the current value from the original mapping."""
        return self.mapping[self.key]

    @value.setter
    def value(self, value: T) -> None:
        self.mapping[self.key] = value
