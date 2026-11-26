"""Managed background tasks: synchronous functions and native async coroutines."""

from __future__ import annotations

import asyncio
from functools import update_wrapper
from inspect import isawaitable, iscoroutinefunction
from threading import Lock, Thread
import time
from typing import Any, Callable, Generic, TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from .core import BlackRainbow

T = TypeVar("T")


class Task(Generic[T]):
    """A callable background operation created with ``@app.task``.

    Both ``def`` and ``async def`` run off the UI thread. Call the decorated
    function normally from a menu action; inspect running/result/error or pass
    it to Loading. Completion callbacks run on the UI thread. Worker failures
    become the error state, even without on_error; callback errors propagate.

    Calling a running task is a no-op (prevents double submission). ``cancel``
    immediately changes UI state and requests coroutine cancellation. Blocking
    Python/I/O cannot be forcibly stopped: its late result is ignored. Use
    bounded I/O timeouts. ``restart`` cancels then runs with new arguments;
    ``retry`` repeats the last call. App shutdown cancels all managed tasks.

    Task state and lifecycle methods belong to the UI thread. Background code
    must return data, never modify Storage or call navigation directly. Separate
    tasks run in separate daemon threads/event loops; asyncio objects must not
    be shared between them. Async code must await blocking I/O helpers.
    """

    def __init__(
        self, app: BlackRainbow, function: Callable[..., T], *,
        on_success: Callable[[T], Any] | None = None,
        on_error: Callable[[BaseException], Any] | None = None,
    ) -> None:
        if not callable(function):
            raise TypeError("A task requires a callable.")
        for callback in (on_success, on_error):
            if callback is not None and (not callable(callback) or iscoroutinefunction(callback)):
                raise TypeError("Task callbacks must be synchronous callables.")
        self.app, self.function = app, function
        self.on_success, self.on_error = on_success, on_error
        self._state = "idle"
        self._result: T | None = None
        self._error: BaseException | None = None
        self._generation = 0
        self._lock = Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._coroutine: asyncio.Task | None = None
        self._started: float | None = None
        self._finished: float | None = None
        self._arguments: tuple[tuple, dict] = ((), {})
        update_wrapper(self, function, updated=())

    @property
    def state(self) -> str:
        """One of idle, running, success, error or cancelled."""
        return self._state

    @property
    def running(self) -> bool:
        """Whether this invocation is still awaiting a result."""
        return self.state == "running"

    @property
    def result(self) -> T | None:
        """Successful result, or None before success (also a valid result)."""
        return self._result

    @property
    def error(self) -> BaseException | None:
        """The original exception, preserved for inspection and retry UI."""
        return self._error

    @property
    def elapsed(self) -> float:
        """Seconds spent on the last invocation, frozen after completion."""
        if self._started is None:
            return 0.0
        return max(0.0, (self._finished if self._finished is not None else time.monotonic()) - self._started)

    def __call__(self, *args: Any, **kwargs: Any) -> Task[T]:
        """Start without blocking the UI; calling while running returns this task."""
        if not self.app.is_running:
            raise RuntimeError("Tasks must be started from an active application loop.")
        if self.running:
            return self
        self._arguments = (args, dict(kwargs))
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._loop = self._coroutine = None
        epoch = self.app._run_epoch
        self._state, self._result, self._error = "running", None, None
        self._started, self._finished = time.monotonic(), None
        self.app.refresh()

        async def execute() -> T:
            with self._lock:
                if generation != self._generation:
                    raise asyncio.CancelledError
                self._loop = asyncio.get_running_loop()
                self._coroutine = asyncio.current_task()
            value = self.function(*args, **kwargs)
            return await value if isawaitable(value) else value

        def complete(state: str, value: Any) -> None:
            if generation != self._generation or epoch != self.app._run_epoch or not self.app.is_running:
                return
            self._state, self._finished = state, time.monotonic()
            callback, argument = None, value
            if state == "success":
                self._result, callback = value, self.on_success
            elif state == "error":
                self._error, callback = value, self.on_error
            if callback is not None:
                result = callback(argument)
                if isawaitable(result):
                    if hasattr(result, "close"):
                        result.close()
                    raise TypeError("Task callbacks must not return awaitables.")

        def worker() -> None:
            try:
                value = asyncio.run(execute())
            except asyncio.CancelledError:
                self.app.post(lambda: complete("cancelled", None))
            except BaseException as error:
                self.app.post(lambda error=error: complete("error", error))
            else:
                self.app.post(lambda: complete("success", value))
            finally:
                with self._lock:
                    if generation == self._generation:
                        self._loop = self._coroutine = None

        try:
            name = getattr(self, "__name__", type(self.function).__name__)
            Thread(target=worker, name=f"black-rainbow-{name}", daemon=True).start()
        except BaseException:
            self._state, self._finished = "cancelled", time.monotonic()
            raise
        return self

    def cancel(self) -> bool:
        """Cancel the invocation and ignore stale results; return whether active."""
        if not self.running:
            return False
        self._state, self._finished = "cancelled", time.monotonic()
        with self._lock:
            self._generation += 1
            loop, coroutine = self._loop, self._coroutine
            self._loop = self._coroutine = None
        if loop is not None and coroutine is not None:
            try:
                loop.call_soon_threadsafe(coroutine.cancel)
            except RuntimeError:
                pass  # The loop already completed while cancellation was queued.
        self.app.refresh()
        return True

    def retry(self) -> Task[T]:
        """Repeat the last arguments, or use function defaults before the first run."""
        args, kwargs = self._arguments
        return self(*args, **kwargs)

    def restart(self, *args: Any, **kwargs: Any) -> Task[T]:
        """Cancel any invocation and immediately start another with new arguments."""
        self.cancel()
        return self(*args, **kwargs)
