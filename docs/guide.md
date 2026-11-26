# BlackRainbow user guide

A BlackRainbow app is a set of functions that build pages from application state. Start with the [one-page greeting](../examples/hello.py), then add actions, routes, and background work as the app grows.

## Build pages and change state

Register each page at a path with `@app.page`. The first route is `/` by default. A page function returns a `Page` containing components in display order. The framework can inject `Navigator`, `Storage`, or `BlackRainbow` into a page function by type.

Put shared data in `app.storage` and change it in actions. Actions are synchronous functions that run in response to keys, menu selections, or background completions. After an action, BlackRainbow rebuilds the page so it reflects the latest state. Moving the selection or focus usually redraws the current page without rebuilding it.

```python
from black_rainbow import BlackRainbow, Menu, Navigator, Page, Storage, Text

app = BlackRainbow({"count": 0})


def increment() -> None:
    app.storage["count"] += 1


@app.page("/")
def home(nav: Navigator, data: Storage) -> Page:
    return Page(
        Text(f"Count = {data['count']}"),
        Menu({"Add one": increment, "About": lambda: nav.go("/about"), "Exit": app.stop}),
    )


@app.page("/about")
def about(nav: Navigator) -> Page:
    return Page(Text("A tiny terminal counter"), Menu({"Back": nav.back}))


if __name__ == "__main__":
    raise SystemExit(app.run())
```

Keep page functions focused on describing the interface. Put I/O in a task and storage writes in an action or completion callback. After changing state directly on the UI thread, call `app.refresh()` to invalidate the cached page.

## Keep navigation and selection predictable

`nav.go("/about")` pushes a route onto the back stack. `nav.back()` or an unhandled Escape returns to the previous route. Use `nav.go(path, replace=True)` to replace the current history entry and `nav.go(path, reset=True)` to clear the destination's local component state before opening it. Reset is useful for a form that should start with a fresh draft every time.

Give a component an explicit `key` when its position can change. Use `MenuItem(..., key=...)` for records that can move as the menu is rebuilt. Pick a stable record ID for the item key. Disabled items stay visible and navigation skips them. Menus with `height` display a scrolling viewport around the selection.

The focused component gets the first chance to handle a key. A page binding gets the next chance, followed by app bindings registered with `app.bind`. Tab and Shift+Tab change focus. `app.focus("search")` focuses a component by its explicit key when it is available on the current page.

## Add text input and live search

`Input` is a single-line editor. Give it an initial value for a local draft and use `on_submit(text)` to save it on Enter. Set `required=True` for a nonblank field, or use a synchronous `validate(text)` callback that returns a message for invalid text or `None` for valid text. `on_cancel` handles Escape when provided.

For live updates, pass `data.bind("query")` to a field. The binding writes each edit to the existing storage entry. `Search` uses the same editor with search-oriented defaults. Filter your data in the page function so the list stays in sync with the query.

```python
from black_rainbow import BlackRainbow, Menu, Page, Search, Storage, Text

app = BlackRainbow({"query": ""})
planets = ("Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune")


@app.page("/")
def search_page(data: Storage) -> Page:
    query = data["query"].casefold()
    matches = [name for name in planets if query in name.casefold()]
    return Page(
        Search(bind=data.bind("query")),
        Text("\n".join(matches) or "No matching planets"),
        Menu({"Exit": app.stop}),
    )


if __name__ == "__main__":
    raise SystemExit(app.run())
```

Type in the search field, then press Tab to move to **Exit**. Search consumes printable characters while focused, so letter shortcuts are available again when focus moves to a menu. Use Ctrl+C for an app-wide exit.

## Run background work

Decorate a function with `@app.task` to run it on a background thread when called from an active app. Tasks can be synchronous or asynchronous. Return any data the page needs, then update storage from `on_success(result)`, which runs on the UI thread. `Loading` animates while a task runs and displays its terminal state after completion.

```python
import asyncio

from black_rainbow import BlackRainbow, Loading, Menu, Page, Text

app = BlackRainbow({"result": "Waiting for a calculation"})


def show_result(value: int) -> None:
    app.storage["result"] = f"Result = {value}"


@app.task(on_success=show_result)
async def calculate() -> int:
    await asyncio.sleep(0.6)
    return sum(range(1, 11))


@app.page("/")
def home() -> Page:
    return Page(
        Text(app.storage["result"]),
        Loading(calculate, "Calculating"),
        Menu({"Start": calculate, "Cancel": calculate.cancel, "Exit": app.stop}),
    )


if __name__ == "__main__":
    raise SystemExit(app.run())
```

Use `fetch_json(url, timeout=8, max_bytes=262_144)` with `await` inside a task to load JSON over HTTP. Validate the response before applying it to your app state. `Task.cancel()` updates the UI immediately and ignores late results. A blocking operation can keep running after cancellation, so set I/O timeouts. `Task.retry()` repeats the last arguments, and `Task.restart(...)` starts again with new arguments. The [Studio network lab](../main.py) shows loading, retry, and an HTTP error in a working app.

## Test without an interactive terminal

Use `app.dispatch()` to send normalized keys and `app.render()` to inspect the frame. Each test can create a new app instance to isolate storage and component state. `strip_ansi()` removes styling before assertions.

Given the counter app above, this checks an action and the back stack.

```python
from black_rainbow import strip_ansi

assert app.dispatch("enter")
assert "Count = 1" in strip_ansi(app.render())
app.dispatch("down")
app.dispatch("enter")
assert app.current_path == "/about"
app.dispatch("esc")
assert app.current_path == "/"
```

For the running event loop, pass `Terminal(input_stream, output_stream, ansi=False)` to `app.run(terminal=...)` to inject streams. The [library tests](../tests) include a fake terminal for testing timers and background completions.

## Build and check distributions

Run these commands from the repository root in a development environment. `build` and `twine` are release tools.

```sh
python -m unittest discover -v
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```

`python -m build` produces a source archive and a wheel in `dist/`.

Maintainers publish from `master` by running **Publish to PyPI** in GitHub Actions. The workflow checks the distributions and uploads them through PyPI Trusted Publishing. Configure the publisher for `justflade/black-rainbow`, `publish.yml`, and the `pypi` environment. [PyPI Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/)
