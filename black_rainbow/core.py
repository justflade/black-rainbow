"""Application, page generators and navigation for BlackRainbow.

Vocabulary:
    Page generator: a synchronous function returning a Page description.
    Component: a reusable UI element, such as Text or Menu.
    Action: a synchronous, zero-argument callback triggered by an event.
    Frame: the rendered text of the current page.
    Focus: the one component receiving keyboard events.
    Storage: application data shared by page generators.

Generators describe UI, not side effects. They run on first display and after
an action or explicit refresh, not on every key. Put I/O in actions/workers.
Local variables in a generator do not persist; use Storage or component state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import heapq
from inspect import Parameter, isawaitable, iscoroutinefunction, signature
import math
from queue import Empty, SimpleQueue
from threading import Thread
import time
from types import MappingProxyType, UnionType
from typing import Any, Callable, Hashable, Mapping, Union, get_args, get_origin, get_type_hints

from .bindings import Binding
from .tasks import Task
from .terminal import Terminal
from .ui import Action, Component, InputResult, StateRegistry

PageGenerator = Callable[..., "Page"]
PageFactory = PageGenerator  # Compatibility with the original terminology.


def _check_action(action: Action) -> None:
    if not callable(action) or iscoroutinefunction(action):
        raise TypeError("An action must be a synchronous callable; use run_worker for blocking work.")


def _bindings(bindings: Mapping[str, Action] | None) -> dict[str, Action]:
    result = dict(bindings or {})
    for key, action in result.items():
        if not isinstance(key, str) or not key:
            raise ValueError("A key binding must use a nonempty key name.")
        if key in ("tab", "shift+tab", "ctrl+c"):
            raise ValueError(f"{key!r} is reserved by the runtime.")
        _check_action(action)
    return result


class Storage(dict[str, Any]):
    """Shared application data, injected into generators by type or name.

    Behaves like a normal dict. Changes made by actions/workers' result
    callbacks are reflected automatically. After changes made outside an
    action, call ``app.refresh()`` on the UI thread or ``app.post(...)`` from
    another thread. Initial data is shallow-copied, never deeply cloned.
    """

    def bind(self, key: str) -> Binding:
        """Reference an existing field: ``Search(bind=storage.bind('query'))``."""
        return Binding(self, key)


@dataclass(frozen=True, init=False)
class Page:
    """An immutable page description returned by a page generator.

    Components appear vertically in argument order. ``separator`` controls the
    text between them. ``bindings`` supplies page-specific key actions; keys
    unhandled by the focused component reach these bindings before app bindings.
    Component keys must be unique within this page. Repeated instances are
    rejected: construct a separate component for each position.
    """

    components: tuple[Component, ...]
    _identities: tuple[Hashable, ...]
    separator: str
    bindings: Mapping[str, Action]

    def __init__(
        self, *components: Component, separator: str = "\n",
        bindings: Mapping[str, Action] | None = None,
    ) -> None:
        keys: set[str] = set()
        instances: set[int] = set()
        identities = []
        for index, component in enumerate(components):
            if not isinstance(component, Component):
                raise TypeError(f"Page component {index} must inherit Component, got {type(component).__name__}.")
            if id(component) in instances:
                raise ValueError("A component instance cannot appear twice in a page.")
            instances.add(id(component))
            if component.key is not None:
                if component.key in keys:
                    raise ValueError(f"Duplicate component key in page: {component.key!r}")
                keys.add(component.key)
            identities.append(component.key if component.key is not None else (index, type(component)))
        object.__setattr__(self, "components", tuple(components))
        object.__setattr__(self, "_identities", tuple(identities))
        object.__setattr__(self, "separator", separator)
        object.__setattr__(self, "bindings", MappingProxyType(_bindings(bindings)))

    def render(self, state_registry: StateRegistry, *, focused: Hashable | None = None) -> str:
        """Build a frame without writing or clearing the terminal.

        ``focused`` is the identity managed by the application. Components own
        only their slice of the supplied page-local state registry.
        """
        fragments = [component.paint({component._identity: state_registry.setdefault(identity, {})},
                                     focused=identity == focused)
                     for component, identity in zip(self.components, self._identities)]
        return self.separator.join(fragment for fragment in fragments if fragment)

    def _scope(self, component: Component, registry: StateRegistry) -> StateRegistry:
        # Page identities belong to the description, never to a shared instance.
        # The component receives only its own mutable slice of page-local state.
        identity = next(identity for candidate, identity in zip(self.components, self._identities)
                        if candidate is component)
        return {component._identity: registry.setdefault(identity, {})}


@dataclass
class Timer:
    """A scheduled action handle. Cancel is idempotent; use it on the UI thread."""

    callback: Action
    deadline: float
    interval: float | None = None
    cancelled: bool = field(default=False, init=False)

    def cancel(self) -> None:
        """Prevent future executions; a currently executing callback finishes."""
        self.cancelled = True


class BlackRainbow:
    """Application container, event dispatcher and terminal event loop.

    Minimal application::

        app = BlackRainbow()

        @app.page("/")
        def home() -> Page:
            return Page(Menu({"Exit": app.stop}))

        app.run()

    Page generators may request BlackRainbow, Navigator or Storage by type,
    regardless of parameter name. The names ``app``, ``navigator``, ``storage``
    also work without annotations for compatibility. Unsupported required
    parameters and duplicate routes are rejected at registration.

    Tab/Shift+Tab switch focus; Ctrl+C stops; unbound Escape goes back. Other
    keys travel through focused component, page bindings, then app bindings.
    Runtime, navigation and state methods are UI-thread-only, except ``post``.
    Use ``build_page``, ``dispatch`` and ``render`` to test without a terminal.
    """

    def __init__(
        self, initial_storage: Mapping[str, Any] | None = None, *,
        bindings: Mapping[str, Action] | None = None,
    ) -> None:
        self._page_functions: dict[str, PageGenerator] = {}
        self._plans: dict[str, list[tuple[Parameter, str | None]]] = {}
        self._current_path = "/"
        self._history = ["/"]
        self.storage = Storage(initial_storage or {})
        self.navigator = Navigator(self)
        self._bindings = _bindings(bindings)
        self._page_states: dict[str, StateRegistry] = {}
        self._focus: dict[str, Hashable | None] = {}
        self._page: Page | None = None
        self._invalidated = True
        self._needs_draw = True
        self._running = False
        self._exit_code = 0
        self._posts: SimpleQueue[Action] = SimpleQueue()
        self._timers: list[tuple[float, int, Timer]] = []
        self._timer_sequence = 0
        self._run_epoch = 0
        self._tasks: list[Task] = []

    @property
    def current_path(self) -> str:
        """The current registered route, including during headless dispatch."""
        return self._current_path

    @property
    def is_running(self) -> bool:
        """Whether the terminal event loop is currently running."""
        return self._running

    @property
    def tasks(self) -> tuple[Task, ...]:
        """Read-only snapshot of registered background operations."""
        return tuple(self._tasks)

    @property
    def focused(self) -> Component | None:
        """The focused component, or None when no component is interactive."""
        page = self.build_page()
        identity = self._focus.get(self.current_path)
        return next((c for c, local_id in zip(page.components, page._identities) if local_id == identity), None)

    def register_page(self, path: str) -> Callable[[PageGenerator], PageGenerator]:
        """Register a page generator at an exact path; alias: ``app.page``.

        Routes start with '/'. No URL parsing or implicit normalization occurs.
        Duplicate routes raise ValueError rather than silently replacing code.
        Dependencies are resolved once at registration, not on each keystroke.
        """
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("A page path must be a string starting with '/'.")

        def decorator(generator: PageGenerator) -> PageGenerator:
            if path in self._page_functions:
                raise ValueError(f"A page generator is already registered at {path!r}.")
            if not callable(generator) or iscoroutinefunction(generator):
                raise TypeError("A page generator must be a synchronous callable returning Page.")
            try:
                hints = get_type_hints(generator)
            except (NameError, TypeError) as exc:
                raise TypeError(f"Cannot resolve annotations for page {path!r}: {exc}") from exc
            providers = {BlackRainbow: "app", Navigator: "navigator", Storage: "storage"}
            plan = []
            for parameter in signature(generator).parameters.values():
                if parameter.kind in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD):
                    continue
                annotation = hints.get(parameter.name, parameter.annotation)
                # Python 3.10's get_type_hints adds Optional for default=None.
                # Also accept explicitly optional built-in dependencies.
                if get_origin(annotation) in (Union, UnionType):
                    members = tuple(member for member in get_args(annotation) if member is not type(None))
                    if len(members) == 1:
                        annotation = members[0]
                provider = next((name for kind, name in providers.items() if annotation is kind), None)
                if provider is None and parameter.name in ("app", "navigator", "storage"):
                    provider = parameter.name
                if provider is None and parameter.default is Parameter.empty:
                    raise TypeError(f"Unsupported required parameter {parameter.name!r} in page {path!r}.")
                plan.append((parameter, provider))
            self._page_functions[path] = generator
            self._plans[path] = plan
            return generator

        return decorator

    page = register_page

    def task(
        self, function: Callable | None = None, *,
        on_success: Callable | None = None, on_error: Callable | None = None,
    ):
        """Decorate a nonblocking operation with automatic lifecycle management.

        ``@app.task`` supports both def and async def. Call it normally from an
        action, e.g. ``Menu({'Load': load})``; add ``Loading(load)`` for automatic
        animation and errors. With arguments use ``@app.task(on_success=save)``.
        Unlike run_worker, this returns a reusable Task with cancel/retry/state.
        """
        def decorator(callback: Callable) -> Task:
            managed = Task(self, callback, on_success=on_success, on_error=on_error)
            self._tasks.append(managed)
            return managed

        return decorator(function) if function is not None else decorator

    def bind(self, key: str, action: Action | None = None):
        """Bind an application key directly or as ``@app.bind('q')``.

        Tab, Shift+Tab and Ctrl+C are reserved by the runtime. Printable key
        names retain case; ``'q'`` and ``'Q'`` are distinct bindings.
        """
        if key in ("tab", "shift+tab", "ctrl+c"):
            raise ValueError(f"{key!r} is reserved by the runtime.")

        def decorator(callback: Action) -> Action:
            self._bindings.update(_bindings({key: callback}))
            return callback

        return decorator(action) if action is not None else decorator

    def refresh(self) -> None:
        """Invalidate the page description; rebuild it before the next frame."""
        self._invalidated = True
        self._needs_draw = True

    def reset_state(self, path: str | None = None) -> None:
        """Forget component state and focus for one route (current by default)."""
        path = self.current_path if path is None else path
        self._page_states.pop(path, None)
        self._focus.pop(path, None)
        if path == self.current_path:
            self.refresh()

    def build_page(self, *, force: bool = False) -> Page:
        """Build/cache the current page and reconcile its local state and focus.

        Removed components lose local state. State on other routes is retained
        until reset_state is called. This method never accesses the terminal.
        """
        if self._page is not None and not self._invalidated and not force:
            return self._page
        path = self.current_path
        if path not in self._page_functions:
            raise ValueError(f"No page generator registered at {path!r}.")
        values = {"app": self, "navigator": self.navigator, "storage": self.storage}
        args, kwargs = [], {}
        for parameter, provider in self._plans[path]:
            value = values[provider] if provider is not None else parameter.default
            if parameter.kind is Parameter.POSITIONAL_ONLY:
                args.append(value)
            elif provider is not None:
                kwargs[parameter.name] = value
        page = self._page_functions[path](*args, **kwargs)
        if not isinstance(page, Page):
            if isawaitable(page) and hasattr(page, "close"):
                page.close()
            raise TypeError(f"Page generator at {path!r} must return Page, got {type(page).__name__}.")
        if path != self.current_path:
            raise RuntimeError("Page generators must not navigate; navigate from an action instead.")
        registry = self._page_states.setdefault(path, {})
        identities = set(page._identities)
        for identity in set(registry) - identities:
            del registry[identity]
        focusable = [identity for c, identity in zip(page.components, page._identities) if c.focusable]
        if self._focus.get(path) not in focusable:
            self._focus[path] = focusable[0] if focusable else None
        self._page, self._invalidated = page, False
        return page

    def render(self) -> str:
        """Return the current frame as text, suitable for snapshots and tests."""
        page = self.build_page()
        return page.render(self._page_states[self.current_path], focused=self._focus[self.current_path])

    def focus(self, key: str) -> None:
        """Focus an enabled component by explicit key, or raise ValueError."""
        page = self.build_page()
        if not any(c.key == key and c.focusable for c in page.components):
            raise ValueError(f"No focusable component with key {key!r} on {self.current_path!r}.")
        self._focus[self.current_path] = key
        self._needs_draw = True

    def _invoke(self, action: Action) -> Any:
        _check_action(action)
        result = action()
        if isawaitable(result):
            if hasattr(result, "close"):
                result.close()
            raise TypeError("Actions must be synchronous; coroutine results are not supported.")
        self.refresh()
        return result

    def dispatch(self, key: str) -> bool:
        """Deliver one normalized key, execute at most one action, return handled.

        Selection/focus changes repaint the cached page. Actions rebuild it.
        Unhandled input does neither. Exceptions propagate to the caller; run
        still restores terminal state before propagating callback errors.
        """
        if key == "ctrl+c":
            self.stop()
            return True
        page = self.build_page()
        if key in ("tab", "shift+tab"):
            candidates = [identity for c, identity in zip(page.components, page._identities) if c.focusable]
            if not candidates:
                return False
            current = self._focus[self.current_path]
            index = candidates.index(current) if current in candidates else 0
            self._focus[self.current_path] = candidates[(index + (-1 if key == "shift+tab" else 1)) % len(candidates)]
            self._needs_draw = True
            return True
        component = self.focused
        if component is not None:
            result = component.on_key(key, page._scope(component, self._page_states[self.current_path]))
            if not isinstance(result, InputResult):
                raise TypeError("Component.on_key must return InputResult.")
            self._needs_draw |= result.changed
            if result.action is not None:
                self._invoke(result.action)
            if result.consumed or result.action is not None:
                return True
        action = page.bindings.get(key, self._bindings.get(key))
        if action is not None:
            self._invoke(action)
            return True
        return self.navigator.back() if key == "esc" else False

    def stop(self, exit_code: int = 0) -> None:
        """Request graceful shutdown. run returns exit_code after cleanup."""
        self._exit_code = exit_code
        self._running = False

    def post(self, action: Action) -> None:
        """Queue an action for the UI thread; safe to call from another thread.

        The loop checks this queue at least every 50ms on selectable inputs.
        Posts before run are allowed; pending posts are discarded when run ends.
        """
        _check_action(action)
        self._posts.put(action)

    def call_later(self, delay: float, action: Action) -> Timer:
        """Schedule one UI-thread action after a finite nonnegative delay."""
        return self._schedule(delay, action, None)

    def call_every(self, interval: float, action: Action) -> Timer:
        """Schedule a repeating action; missed intervals are skipped, not replayed."""
        if interval <= 0:
            raise ValueError("A repeating interval must be positive.")
        return self._schedule(interval, action, interval)

    def _schedule(self, delay: float, action: Action, interval: float | None) -> Timer:
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("Timer delay must be finite and nonnegative.")
        _check_action(action)
        timer = Timer(action, time.monotonic() + delay, interval)
        self._push_timer(timer)
        return timer

    def _push_timer(self, timer: Timer) -> None:
        self._timer_sequence += 1
        heapq.heappush(self._timers, (timer.deadline, self._timer_sequence, timer))

    def run_worker(
        self, work: Callable[[], Any], *, on_result: Callable[[Any], Any] | None = None,
        on_error: Callable[[Exception], Any] | None = None,
    ) -> Thread:
        """Run blocking work in a daemon thread; deliver results on the UI thread.

        Must be called while run is active. Work must not mutate UI state;
        use on_result/on_error for that. Unhandled worker exceptions propagate
        from the event loop after terminal cleanup. Late results after shutdown
        are ignored. Threads cannot be forcibly cancelled: work must manage its
        own timeouts/resources. This helper is for blocking I/O, not CPU work.
        """
        if not self.is_running:
            raise RuntimeError("run_worker requires an active application loop.")
        _check_action(work)
        if on_result is not None:
            _check_action(on_result)
        if on_error is not None:
            _check_action(on_error)
        epoch = self._run_epoch

        def deliver(value: Any, error: Exception | None = None) -> None:
            if not self.is_running or epoch != self._run_epoch:
                return
            if error is not None:
                if on_error is None:
                    raise error
                return on_error(error)
            if on_result is not None:
                return on_result(value)

        def worker() -> None:
            try:
                value = work()
                if isawaitable(value):
                    if hasattr(value, "close"):
                        value.close()
                    raise TypeError("Worker work must be synchronous.")
            except Exception as error:
                self.post(lambda error=error: deliver(None, error))
            else:
                self.post(lambda: deliver(value))

        thread = Thread(target=worker, name="black-rainbow-worker", daemon=True)
        thread.start()
        return thread

    def _pump(self) -> None:
        # Bound batches prevent producers and zero-delay timers starving input.
        for _ in range(100):
            try:
                action = self._posts.get_nowait()
            except Empty:
                break
            self._invoke(action)
            if not self.is_running:
                return
        now = time.monotonic()
        for _ in range(100):
            if not self._timers or self._timers[0][0] > now:
                break
            _, _, timer = heapq.heappop(self._timers)
            if timer.cancelled:
                continue
            self._invoke(timer.callback)
            if not self.is_running:
                return
            if timer.interval is not None and not timer.cancelled:
                timer.deadline = time.monotonic() + timer.interval
                self._push_timer(timer)

    def run(self, initial_path: str | None = None, *, terminal: Terminal | None = None) -> int:
        """Run until stop, Ctrl+C or EOF, always restoring the terminal.

        A supplied Terminal allows stream injection and plain-output mode.
        Timers and pending posts are cleared on exit; navigation/storage/state
        remain available for inspection or another run. Callback exceptions are
        deliberately propagated after cleanup. Requires Python 3.10 or newer.
        """
        if self.is_running:
            raise RuntimeError("The application is already running.")
        if initial_path is not None:
            self.navigator.go(initial_path, replace=True)
            self._history = [initial_path]
        self.build_page(force=True)
        self._running, self._exit_code = True, 0
        self._run_epoch += 1
        self._needs_draw = True
        try:
            with (terminal if terminal is not None else Terminal()) as session:
                size = session.size
                next_frame = math.inf
                while self.is_running:
                    self._pump()
                    if not self.is_running:
                        break
                    page = self.build_page()
                    now = time.monotonic()
                    if self._needs_draw or session.size != size or now >= next_frame:
                        session.draw(self.render(), force=session.size != size)
                        size = session.size
                        self._needs_draw = False
                        intervals = [component.refresh_interval for component in page.components
                                     if component.refresh_interval is not None]
                        if any(not math.isfinite(interval) or interval <= 0 for interval in intervals):
                            raise ValueError("Component refresh_interval must be finite and positive.")
                        next_frame = now + min(intervals) if intervals else math.inf
                    while self._timers and self._timers[0][2].cancelled:
                        heapq.heappop(self._timers)
                    timeout = min(0.05, max(0.0, self._timers[0][0] - time.monotonic())) if self._timers else 0.05
                    timeout = min(timeout, max(0.0, next_frame - time.monotonic()))
                    key = session.read_key(timeout)
                    if key is not None:
                        self.dispatch(key)
        except (KeyboardInterrupt, EOFError):
            self.stop()
        finally:
            self._running = False
            self._run_epoch += 1
            for task in self._tasks:
                task.cancel()
            for _, _, timer in self._timers:
                timer.cancel()
            self._timers.clear()
            self._posts = SimpleQueue()
        return self._exit_code


class Navigator:
    """Exact-route navigation with a back stack and per-route component state."""

    def __init__(self, app: BlackRainbow) -> None:
        self._app = app

    @property
    def path(self) -> str:
        """Current path; equivalent to app.current_path."""
        return self._app.current_path

    @property
    def history(self) -> tuple[str, ...]:
        """Read-only snapshot of the navigation back stack."""
        return tuple(self._app._history)

    def go(self, path: str, *, replace: bool = False, reset: bool = False) -> None:
        """Navigate; replace edits history, reset discards the destination's local state.

        Use ``reset=True`` when reopening a form to discard an unsaved draft.
        Normal navigation preserves local state such as menu selection.
        """
        if path not in self._app._page_functions:
            raise ValueError(f"Cannot navigate to unregistered path: {path!r}")
        if reset:
            self._app.reset_state(path)
        if path == self.path:
            return
        if replace:
            self._app._history[-1] = path
        else:
            self._app._history.append(path)
        self._app._current_path = path
        self._app.refresh()

    def back(self) -> bool:
        """Return to the previous route, reporting whether navigation occurred."""
        if len(self._app._history) <= 1:
            return False
        self._app._history.pop()
        self._app._current_path = self._app._history[-1]
        self._app.refresh()
        return True
