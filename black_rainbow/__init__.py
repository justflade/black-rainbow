"""BlackRainbow: dependency-free, function-first terminal user interfaces.

Page generators return Page descriptions. Components render text, actions
change application data, and the runtime manages focus, state and terminal
cleanup. Everything exported here belongs to the public API.

Terminology / терминология:
    Page generator / генератор страницы: a function returning Page.
    Component / компонент: an element describing part of the interface.
    Action / действие: a synchronous event callback.
    Frame / кадр: rendered page text.
    Focus / фокус: the component receiving keyboard input.
    Storage / хранилище: shared application data.
"""

from .core import BlackRainbow, Navigator, Page, PageGenerator, Storage, Timer
from .bindings import Binding
from .fields import Input, Search
from .http import fetch_json
from .loading import Loading, Spinner
from .tasks import Task
from .style import Color, Style, strip_ansi
from .terminal import Terminal
from .ui import Action, Component, InputResult, Menu, MenuItem, StateRegistry, Text

__all__ = [
    "Action", "BlackRainbow", "Color", "Component", "InputResult", "Menu",
    "MenuItem", "Navigator", "Page", "PageGenerator", "StateRegistry",
    "Storage", "Style", "Terminal", "Text", "Timer", "strip_ansi",
    "Binding", "Input", "Search", "Task", "Loading", "Spinner", "fetch_json",
]
