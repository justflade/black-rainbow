"""BlackRainbow Studio: an interactive showcase of the current public API.

Run ``python main.py``. Data is kept in memory; user files are never modified.
The network lab makes a real GET to JSONPlaceholder and imports public sample
tasks. Other pages work offline. No packages or API keys are needed.

The home menu demonstrates mapping shorthand. Task menus use MenuItem for
stable identity and disabled actions. Appearance demonstrates customization,
Search/Input demonstrate built-in text editing and binding. The lab uses
@app.task with async def and Loading; cancellation, animation and errors are
managed by the framework. create_app() provides isolated test apps.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from black_rainbow import (
    BlackRainbow, Input, Loading, Menu, MenuItem, Navigator, Page, Search,
    Storage, Style, Text, fetch_json,
)

TASKS_URL = "https://jsonplaceholder.typicode.com/todos?_limit=8"
ERROR_URL = "https://jsonplaceholder.typicode.com/this-route-does-not-exist"

PALETTES = {"Aurora": "cyan", "Ember": "yellow", "Orchid": "magenta", "Mono": None}
TASK_TITLES = (
    "Sketch a terminal dashboard", "Choose a color palette",
    "Build the first page", "Connect navigation",
    "Add a keyboard shortcut", "Try a disabled menu item",
    "Filter a long list", "Preserve selection after sorting",
    "Switch focus with Tab", "Load data in the background",
    "Handle a worker error", "Ship a dependency-free demo",
)


def accent(data: Storage) -> Style:
    """Create the selected-item style from shared appearance settings."""
    color = PALETTES[data["palette"]]
    return Style(fg="black", bg=color, bold=True) if color else Style(reverse=True)


def menu_options(data: Storage) -> dict[str, Any]:
    """Share ordinary Menu keyword arguments across the showcase's pages."""
    return {
        "selected_style": accent(data), "pointer": data["pointer"],
        "unselected_prefix": " " * len(data["pointer"]), "wrap": data["wrap"],
    }


def heading(title: str, data: Storage) -> Text:
    """Build a compact, ASCII-safe heading that fits an 80-column terminal."""
    return Text(
        f"BLACK RAINBOW  /  {title}\n" + "-" * 64,
        style=Style(fg=PALETTES[data["palette"]], bold=True),
    )


def footer(hint: str, data: Storage, *, has_search: bool = False) -> Text:
    """Keep local controls and the latest action result visible on each page."""
    controls = ("Search consumes letters. Enter/Esc: finish | Ctrl+C: quit" if has_search
                else "Esc: back | h: home | ?: help | q / Ctrl+C: quit")
    return Text(
        f"\n{hint}\n{controls}\n"
        f"{data['notice'][:64]}",
        style=Style(dim=True),
    )


def create_app() -> BlackRainbow:
    """Create a fresh Studio with independent demo data and page generators."""
    app = BlackRainbow({
        "palette": "Aurora", "pointer": "> ", "wrap": True, "height": 5,
        "tasks": [{"id": i, "title": title, "done": i in (2, 4, 6)}
                  for i, title in enumerate(TASK_TITLES, start=1)],
        "next_id": len(TASK_TITLES) + 1, "selected_task": None,
        "query": "", "filter": "All", "sort": "Created",
        "notice": "Welcome. Explore; all changes stay in this demo session.",
        "imported": 0,
    })
    data = app.storage
    app.bind("q", app.stop)
    app.bind("h", lambda: app.navigator.go("/"))
    app.bind("?", lambda: app.navigator.go("/help"))

    def notify(message: str) -> None:
        """Set the footer message; the enclosing action triggers regeneration."""
        data["notice"] = message

    def cycle(name: str, values: tuple) -> None:
        """Cycle one setting while leaving component selection intact."""
        data[name] = values[(values.index(data[name]) + 1) % len(values)]
        notify(f"{name.title()}: {data[name]}")

    def visible_tasks() -> list[dict]:
        """Filter and sort a copy; stable item keys keep selection meaningful."""
        query = data["query"].casefold()
        tasks = [task for task in data["tasks"] if query in task["title"].casefold()
                 and (data["filter"] == "All" or task["done"] == (data["filter"] == "Done"))]
        if data["sort"] == "Title":
            tasks.sort(key=lambda task: task["title"].casefold())
        elif data["sort"] == "Newest":
            tasks.sort(key=lambda task: task["id"], reverse=True)
        return tasks

    def open_task(task_id: int) -> None:
        """Select an item by stable ID and navigate to its detail page."""
        data["selected_task"] = task_id
        app.navigator.go("/task")

    def add_task() -> None:
        """Append demo data without touching any real project or filesystem."""
        task_id = data["next_id"]
        data["next_id"] += 1
        data["tasks"].append({"id": task_id, "title": f"New idea #{task_id}", "done": False})
        data["query"], data["filter"] = "", "All"
        notify(f"Added New idea #{task_id}. Try sorting: selection stays stable.")

    def leave_search() -> None:
        """Return to results, or to actions if the search produced no matches."""
        app.focus("tasks" if visible_tasks() else "task_actions")

    def current_task() -> dict | None:
        """Look up the selected record, including after deletion/filter changes."""
        return next((task for task in data["tasks"] if task["id"] == data["selected_task"]), None)

    def toggle_task() -> None:
        """Toggle a record; returning to the list preserves selection by ID."""
        task = current_task()
        if task is not None:
            task["done"] = not task["done"]
            notify(f"{'Completed' if task['done'] else 'Reopened'}: {task['title']}")

    def edit_task() -> None:
        """Start a fresh editing session; a cancelled draft never leaks into it."""
        app.navigator.go("/task/edit", reset=True)

    def save_title(title: str) -> None:
        """Commit validated form data; the Input widget owns editing/validation."""
        task = current_task()
        if task is not None:
            task["title"] = title.strip()
            notify(f"Saved: {task['title']}")
        app.navigator.back()

    def delete_task() -> None:
        """Delete only the selected in-memory demo record and return to its list."""
        task = current_task()
        if task is not None:
            data["tasks"].remove(task)
            notify(f"Deleted demo task: {task['title']}")
        app.navigator.back()

    def import_tasks(records: list[dict]) -> None:
        """Merge remote demo records locally; retries do not duplicate imports."""
        existing = {task.get("remote_id") for task in data["tasks"]}
        imported = 0
        for record in records:
            remote_id = record["id"]
            if remote_id in existing:
                continue
            data["tasks"].append({"id": data["next_id"], "remote_id": remote_id,
                                  "title": record["title"], "done": record["completed"]})
            existing.add(remote_id)
            data["next_id"] += 1
            imported += 1
        data["imported"] = imported
        notify(f"Imported {imported} public tasks. Edit them on the task board.")

    @app.task(on_success=import_tasks, on_error=lambda error: notify(f"Request failed: {error}"))
    async def download_tasks(url: str = TASKS_URL) -> list[dict]:
        """Fetch real JSON in the background; validate it before changing UI data."""
        payload = await fetch_json(url, timeout=8, max_bytes=262_144)
        if not isinstance(payload, list):
            raise ValueError("Expected a JSON list of tasks.")
        records = []
        for record in payload[:8]:
            if (not isinstance(record, dict) or type(record.get("id")) is not int
                    or not isinstance(record.get("title"), str)
                    or type(record.get("completed")) is not bool):
                raise ValueError("The server returned an invalid task.")
            title = " ".join("".join(char for char in record["title"] if char.isprintable()).split())[:60]
            if not title:
                raise ValueError("The server returned an empty task title.")
            records.append({"id": record["id"], "title": title, "completed": record["completed"]})
        return records

    @app.page("/")
    def home_page(nav: Navigator, state: Storage) -> Page:
        """Generate the landing page; mapping shorthand keeps simple menus small."""
        total = len(state["tasks"])
        done = sum(task["done"] for task in state["tasks"])
        return Page(
            heading("STUDIO", state),
            Text("A small app. A tour of the current BlackRainbow API.\n"),
            Text(f"TASKS {total:02d}   DONE {done:02d}   PALETTE {state['palette']}\n"),
            Menu({
                "Task board      / search, filters, stable selection": lambda: nav.go("/tasks"),
                "Appearance      / styles, pointers, keyboard controls": lambda: nav.go("/appearance"),
                "Network lab     / real HTTP, loading, cancellation": lambda: nav.go("/lab"),
                "Help & concepts / controls and framework vocabulary": lambda: nav.go("/help"),
                "Exit Studio": app.stop,
            }, key="home", **menu_options(state)),
            footer("Up/Down or w/s: move | Enter/Space: choose", state),
        )

    @app.page("/tasks")
    def tasks_page(state: Storage) -> Page:
        """Generate a dynamic menu plus independent search and action focus areas."""
        tasks = visible_tasks()
        actions = [
            MenuItem(f"Filter: {state['filter']}", partial(cycle, "filter", ("All", "Open", "Done")), key="filter"),
            MenuItem(f"Sort: {state['sort']}", partial(cycle, "sort", ("Created", "Title", "Newest")), key="sort"),
            MenuItem("Add a demo task", add_task, key="add"),
        ]
        return Page(
            heading("TASK BOARD", state),
            Text(f"{len(tasks)} matches / {len(state['tasks'])} tasks | [x] done, [ ] open\n"),
            Menu([
                MenuItem(f"[{'x' if task['done'] else ' '}] {task['title']}",
                         partial(open_task, task["id"]), key=str(task["id"]))
                for task in tasks
            ], key="tasks", height=state["height"], **menu_options(state),
                empty_text="  No matches. Clear search with Ctrl+U."),
            Search(bind=state.bind("query"), key="search",
                   on_submit=lambda _: leave_search(), on_cancel=leave_search),
            Text("\nActions (Tab switches between list / search / actions):"),
            Menu(actions, key="task_actions", **menu_options(state)),
            footer("/: search | f: filter | o: sort | a: add | Home/End: jump", state, has_search=True),
            bindings={"/": lambda: app.focus("search"), "a": add_task,
                      "f": partial(cycle, "filter", ("All", "Open", "Done")),
                      "o": partial(cycle, "sort", ("Created", "Title", "Newest"))},
        )

    @app.page("/task")
    def task_page(nav: Navigator, state: Storage) -> Page:
        """Generate record details; changes are reflected on the previous page."""
        task = current_task()
        if task is None:
            return Page(heading("TASK", state), Text("This demo task no longer exists."),
                        Menu({"Back": nav.back}, **menu_options(state)))
        return Page(
            heading("TASK DETAILS", state),
            Text(f"\n{task['title']}\nRecord #{task['id']:02d} | {'Completed' if task['done'] else 'Open'}\n"),
            Menu([
                MenuItem("Reopen task" if task["done"] else "Mark as completed", toggle_task, key="toggle"),
                MenuItem("Edit title", edit_task, key="edit"),
                MenuItem("Delete this demo task", delete_task, key="delete"),
                MenuItem("Back to task board", nav.back, key="back"),
            ], key="details", **menu_options(state)),
            footer("e: edit title | Enter: run action | Changes stay in memory", state),
            bindings={"e": edit_task},
        )

    @app.page("/task/edit")
    def edit_page(nav: Navigator, state: Storage) -> Page:
        """Generate a form; Input handles cursor, selection, validation and submit."""
        task = current_task()
        if task is None:
            return Page(heading("EDIT TASK", state), Text("No task selected."), Menu({"Back": nav.back}))
        return Page(
            heading("EDIT TASK", state),
            Text(f"\nRecord #{task['id']:02d} | Changes are saved only on Enter.\n"),
            Input(task["title"], label="Title", key="title", required=True,
                  max_length=60, width=50, on_submit=save_title, on_cancel=nav.back),
            Text("\nEnter: save | Esc: discard\nLeft/Right, Home/End: cursor | Ctrl+A: select all\nBackspace/Delete: remove | Ctrl+U: clear"),
            footer("While editing, letters belong to the field. Ctrl+C: quit", state, has_search=True),
        )

    @app.page("/appearance")
    def appearance_page(state: Storage) -> Page:
        """Generate settings and a second menu showing changes immediately."""
        return Page(
            heading("APPEARANCE", state),
            Text("Changes apply across Studio. Tab focuses the preview.\n"),
            Menu([
                MenuItem(f"Palette: {state['palette']}", partial(cycle, "palette", tuple(PALETTES)), key="palette"),
                MenuItem(f"Pointer: {state['pointer'].strip()}", partial(cycle, "pointer", ("> ", "-> ", "* ")), key="pointer"),
                MenuItem(f"Wrap navigation: {'On' if state['wrap'] else 'Off'}", partial(cycle, "wrap", (True, False)), key="wrap"),
                MenuItem(f"List viewport: {state['height']} rows", partial(cycle, "height", (3, 5, 7)), key="height"),
            ], key="settings", **menu_options(state)),
            Text("\nLIVE PREVIEW / a second focus area"),
            Menu([
                MenuItem("Enabled action", lambda: notify("Preview action activated.")),
                MenuItem("Unavailable action (disabled)", enabled=False),
                MenuItem("Another enabled action", lambda: notify("Disabled items are skipped.")),
            ], key="preview", **menu_options(state),
                bindings={"next": ("down", "s", "j"), "previous": ("up", "w", "k")}),
            footer("Tab / Shift+Tab: focus | j/k also work in the preview", state),
        )

    @app.page("/lab")
    def lab_page(nav: Navigator, state: Storage) -> Page:
        """Generate real networking controls using managed Task/Loading state."""
        return Page(
            heading("NETWORK LAB", state),
            Text("GET jsonplaceholder.typicode.com/todos?_limit=8\n"),
            Loading(download_tasks, "Downloading public tasks", done=f"Imported {state['imported']} new tasks.",
                    idle="Ready. Choose Download to make a real HTTP request."),
            Menu([
                MenuItem("Download public tasks", download_tasks, key="load", enabled=not download_tasks.running),
                MenuItem("Request a real HTTP 404", partial(download_tasks, ERROR_URL), key="error", enabled=not download_tasks.running),
                MenuItem("Cancel request", download_tasks.cancel, key="cancel", enabled=download_tasks.running),
                MenuItem("Retry last request", download_tasks.retry, key="retry", enabled=download_tasks.state in ("error", "cancelled")),
                MenuItem("Back to previous page", nav.back, key="back"),
            ], key="jobs", **menu_options(state)),
            Text("\nDownloaded records appear on the task board.\nYou can navigate while downloading. Offline errors are handled.\nCancel ignores late results; socket timeout is 8 seconds."),
            footer("A real GET; task edits stay local and are never uploaded", state),
        )

    @app.page("/help")
    def help_page(nav: Navigator, state: Storage) -> Page:
        """Generate concise vocabulary and keyboard help for the showcase."""
        return Page(
            heading("HELP & CONCEPTS", state),
            Text(
                "\nPage generator  A function returning a Page description.\n"
                "Component       An element: Text, Menu, or your own class.\n"
                "Action          A callback that changes data or navigates.\n"
                "Storage         Shared application data for this session.\n"
                "Focus           The one component receiving keyboard input.\n"
                "Frame           The text rendered from the current page.\n\n"
                "Up/Down, w/s    Move through an active menu.\n"
                "Enter, Space    Activate the selected item.\n"
                "Tab, Shift+Tab  Switch between interactive components.\n"
                "Home, End       Jump to the first or last menu entry.\n"
                "Search field    Type text; Backspace edits; Ctrl+U clears.\n"
                "                Enter/Escape returns focus to the list.\n"
                "Ctrl+C          Always quits, including during search.\n"
            ),
            Menu({"Back": nav.back}, key="help", **menu_options(state)),
            footer("No dependencies. Networking only when requested in the lab.", state),
        )

    return app


app = create_app()

if __name__ == "__main__":
    raise SystemExit(app.run())
