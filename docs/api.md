# BlackRainbow API reference

Import the following names from `black_rainbow`. The [user guide](guide.md) shows how to combine them in complete apps.

## Application and routing

| API | Behavior |
| --- | --- |
| `BlackRainbow(initial_storage=None, *, bindings=None)` | Creates an app. Initial storage is shallow-copied into a `Storage` dictionary. |
| `app.page(path)` / `app.register_page(path)` | Registers a synchronous page function returning `Page`. Paths start with `/` and must be unique. `PageGenerator` is the callable type alias. |
| `app.run(initial_path=None, *, terminal=None)` | Runs the event loop and returns an exit code. It opens `/` by default on a new app. An explicit `initial_path` starts a fresh back stack. Terminal settings are restored on exit. |
| `app.stop(exit_code=0)` | Stops the current run. Use `raise SystemExit(app.run())` to return the code to the shell. |
| `app.bind(key, action)` / `@app.bind(key)` | Registers a keyboard action at app scope. |
| `app.current_path`, `app.navigator`, `app.storage` | Expose the active route, `Navigator`, and shared storage. |
| `app.focused`, `app.focus(key)` | Inspect the focused component or move focus to an available component by key. |
| `app.refresh()`, `app.reset_state(path=None)` | Invalidate the current page or discard the component state and focus for one route. |
| `app.build_page(force=False)`, `app.render()`, `app.dispatch(key)` | Build the current page, render it to a string, or send a normalized key. Dispatch returns whether the key was handled. These methods work without entering the event loop. |
| `Navigator.go(path, *, replace=False, reset=False)` | Opens a registered route. `replace` replaces the current history entry and `reset` clears local state at the destination. |
| `Navigator.back()`, `Navigator.path`, `Navigator.history` | Go back if possible, read the current route, or read the back stack as a tuple. |
| `Storage.bind(key)` / `Binding(mapping, key)` | Creates a reference to an existing mapping entry. Assign to `binding.value` to update that entry. |

Page functions can request `BlackRainbow`, `Navigator`, or `Storage` by type. The parameter names `app`, `navigator`, and `storage` also work. `Action` is the type alias for a synchronous, zero-argument callback. Application methods and state belong to the UI thread, with `app.post()` available to other threads.

## Pages and components

| API | Behavior |
| --- | --- |
| `Page(*components, separator="\n", bindings=None)` | An immutable description of a vertical sequence of components. Use `bindings` for page-specific shortcuts. Component keys must be unique within each page. |
| `Text(text, *, style=None, key=None)` | Static text with optional styling. Newlines in `text` are preserved. |
| `Menu(items, *, key=None, ...)` | Accepts a sequence of `MenuItem` objects or a mapping from labels to actions. Use `height` for scrolling, `wrap=False` to stop at either end, and `initial_index` for the initial selection. |
| `MenuItem(text, action=None, key=None, enabled=True)` | Adds a menu entry with an optional action and stable key. Disabled entries are visible and skipped during navigation. |
| `Input(value=None, *, bind=None, ...)` | A single-line editor. Options include `label`, `placeholder`, `required`, `validate`, `on_change`, `on_submit`, `on_cancel`, `max_length`, `width`, and `style`. |
| `Search(value=None, **options)` | An `Input` with search defaults. Down behaves like Enter. Use a binding for live filtering and `on_submit` to move focus when desired. |
| `Spinner(label="Loading", *, frames=..., interval=0.1, ...)` | Animates a label in place at the specified interval in seconds. |
| `Loading(task, label="Loading", *, idle="Ready", done="Done", ...)` | Shows a task's status and animates while it runs. Supports custom idle, done, and cancelled labels and a `show_elapsed` flag. |
| `Style(fg=None, bg=None, ...)` / `Color` | An immutable callable style. `Color` accepts names such as `cyan` and `bright_red`, palette indexes from 0 to 255, or RGB tuples. Style flags include `bold`, `dim`, `italic`, `underline`, `blink`, `reverse`, and `strikethrough`. |
| `strip_ansi(text)` | Removes CSI and OSC escape sequences from rendered text. |

Menu styling options include `selected_style`, `unselected_style`, `disabled_style`, `inactive_style`, `pointer`, `unselected_prefix`, and `empty_text`. Override the keys for `previous`, `next`, `activate`, `first`, or `last` with the `bindings` mapping. For example, `bindings={"next": ("down", "j")}` assigns Down and `j` to move forward.

For fields, pass an initial `value` or a `bind`. A binding writes changes before `on_change(text)` runs. `on_submit(text)` runs after successful validation on Enter. A synchronous validator returns an error message or `None`. Widget widths and limits count Unicode code points. The terminal determines how much space the resulting text occupies.

## Keyboard controls

| Context | Keys |
| --- | --- |
| App | Ctrl+C exits. Tab and Shift+Tab move focus. Unhandled Escape goes back. |
| Menu | Up/Down or `w`/`s` move, Home/End jump, and Enter/Space select. |
| Input and Search | Left/Right and Home/End move the caret. Ctrl+A selects all. Shift with movement keys extends selection when the terminal reports those modifiers. |
| Input and Search | Backspace/Delete remove text. Ctrl+U clears the field, Ctrl+K deletes to the end, and Ctrl+W deletes the previous word. |
| Search | Enter and Down submit. Tab moves focus to the next interactive component. |

Key identifiers use lowercase names such as `"shift+tab"`, `"ctrl+a"`, and `"space"`. Printable characters retain their case. Ctrl+C, Tab, and Shift+Tab are reserved by the event loop.

## Tasks, timers, and messages

| API | Behavior |
| --- | --- |
| `@app.task` / `@app.task(on_success=..., on_error=...)` | Wraps a synchronous or asynchronous function in a reusable `Task`. Invoke it during an active app run. Completion callbacks are synchronous and run on the UI thread. |
| `Task.state`, `Task.running`, `Task.result`, `Task.error`, `Task.elapsed` | Inspect a task. States are `idle`, `running`, `success`, `error`, and `cancelled`. Elapsed time is in seconds. `app.tasks` returns the registered tasks as a tuple. |
| `Task.cancel()`, `Task.retry()`, `Task.restart(*args, **kwargs)` | Cancel an active call, repeat the last call, or replace a call with one using new arguments. |
| `await fetch_json(url, *, timeout=10, max_bytes=1_048_576, headers=None)` | Fetches and decodes JSON from an HTTP(S) URL. The timeout applies to socket operations. HTTP, decoding, and size errors propagate to the caller. |
| `app.call_later(delay, action)`, `app.call_every(interval, action)` | Schedule a one-shot or repeating UI action. Durations are in seconds. Each returns a `Timer` with a `cancel()` method. |
| `app.post(action)` | Queues a synchronous action for the UI thread. It is safe to call from another thread. |
| `app.run_worker(work, *, on_result=None, on_error=None)` | Runs synchronous work in a daemon thread and returns the thread. The callbacks run on the UI thread. An unhandled worker error propagates after terminal cleanup. |

Repeated calls to a running `Task` leave its current invocation in place. Tasks can complete after navigation. Each async task invocation owns its event loop, so create async resources in the invocation that uses them. On exit, the app cancels managed tasks and timers and clears pending posts.

## Terminal and custom components

`Terminal(input_stream=None, output_stream=None, *, ansi=None, color=None, alternate_screen=True, escape_delay=0.035)` manages a session. It detects ANSI support, respects `NO_COLOR`, and writes plain frames to redirected output. Pass `color=False` to preserve cursor control with plain text, or `ansi=False` for a stream with no cursor control. Use an interactive terminal for immediate keyboard and resize events. Output wraps according to the terminal's width.

Subclass `Component` to create a widget. Implement `render(registry)` and set `focusable = True` for a widget that accepts input. Override `paint(registry, *, focused)` for a focus-specific appearance and `on_key(key, registry)` to return an `InputResult`. Set `refresh_interval` to a positive duration in seconds to repaint automatically.

`StateRegistry` is the type alias for component state storage. Keep widget state in `self.state(registry)` so it survives page rebuilds. State is scoped to a route and identified by the component's explicit key, or by position and type. `InputResult(consumed=False, changed=False, action=None)` can consume a key, request a repaint, or ask the app to execute an action and rebuild the page.
