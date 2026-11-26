"""Animated loading components; repaint scheduling belongs to the runtime."""

from __future__ import annotations

import math
import time
from typing import Sequence

from .style import Style
from .tasks import Task
from .ui import Component, StateRegistry


class Spinner(Component):
    """An animated label, with ASCII frames by default.

    ``Spinner('Working')`` requests automatic repaint without an application
    timer. Frame cadence is configurable; page generators are not rerun for
    animation ticks. Alternate frames may contain Unicode if the terminal can
    display it. The component does not receive focus or start work itself.
    """

    def __init__(
        self, label: str = "Loading", *, frames: Sequence[str] = ("|", "/", "-", "\\"),
        interval: float = 0.1, style: Style | None = None, key: str | None = None,
    ) -> None:
        super().__init__(key)
        if not frames or not all(isinstance(frame, str) and frame for frame in frames):
            raise ValueError("Spinner frames must be nonempty strings.")
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("Spinner interval must be finite and positive.")
        self.label, self.frames, self.interval = label, tuple(frames), interval
        self.style = style or Style(fg="cyan")

    @property
    def refresh_interval(self) -> float:
        """Request animation frames from the application, without timer callbacks."""
        return self.interval

    def render(self, state_registry: StateRegistry) -> str:
        """Render the frame for the current monotonic time."""
        return self.style(f"{self.frames[int(time.monotonic() / self.interval) % len(self.frames)]} {self.label}")


class Loading(Spinner):
    """Present the complete lifecycle of a managed Task in one component.

    Example::

        @app.task
        async def load():
            return await fetch_json(url)

        Page(Loading(load, 'Fetching data'), Menu({'Load': load}))

    Running shows an animated label and elapsed seconds; idle/success/error/
    cancellation show stable text. Errors are displayed rather than requiring
    a custom callback. Override labels/frames/style to match your application.
    """

    def __init__(
        self, task: Task, label: str = "Loading", *, idle: str = "Ready",
        done: str = "Done", cancelled: str = "Cancelled", show_elapsed: bool = True,
        **options,
    ) -> None:
        if not isinstance(task, Task):
            raise TypeError("Loading requires a managed Task created by @app.task.")
        super().__init__(label, **options)
        self.task, self.idle, self.done, self.cancelled = task, idle, done, cancelled
        self.show_elapsed = show_elapsed

    @property
    def refresh_interval(self) -> float | None:
        """Animate only while the task is running; stop repainting after completion."""
        return self.interval if self.task.running else None

    def render(self, state_registry: StateRegistry) -> str:
        """Show status without exposing multiline exception/control sequences."""
        if self.task.running:
            line = super().render(state_registry)
            return line + (f" ({self.task.elapsed:.1f}s)" if self.show_elapsed else "")
        if self.task.state == "error":
            message = " ".join(str(self.task.error).split())
            message = "".join(char for char in message if char.isprintable())[:70]
            return Style(fg="red")(f"Error: {message or type(self.task.error).__name__}")
        return {"success": self.done, "cancelled": self.cancelled}.get(self.task.state, self.idle)
