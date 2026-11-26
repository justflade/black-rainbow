"""User journeys through the showcase, using only its public app interface."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import unittest
from unittest.mock import patch

from black_rainbow import Menu, strip_ansi
from main import PALETTES, create_app
from tests.test_core import FakeTerminal


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()

    def test_task_journey_preserves_selected_record_after_edit(self):
        self.app.dispatch("enter")
        self.assertEqual(self.app.current_path, "/tasks")
        self.app.dispatch("down")
        self.app.dispatch("down")
        self.app.dispatch("enter")
        self.assertEqual(self.app.storage["selected_task"], 3)
        self.app.dispatch("enter")
        self.assertTrue(self.app.storage["tasks"][2]["done"])
        self.app.dispatch("e")
        self.assertEqual(self.app.current_path, "/task/edit")
        self.app.dispatch("ctrl+a")
        self.app.dispatch("backspace")
        self.app.dispatch("enter")
        self.assertIn("This field is required.", self.app.render())
        for key in "New title":
            self.app.dispatch(key)
        self.app.dispatch("enter")
        self.assertEqual(self.app.current_path, "/task")
        self.app.dispatch("esc")
        self.assertIn("> [x] New title", strip_ansi(self.app.render()))

    def test_search_consumes_shortcuts_and_handles_no_results(self):
        self.app.navigator.go("/tasks")
        self.app.dispatch("/")
        for key in "qЖ":
            self.app.dispatch(key)
        self.assertEqual(self.app.storage["query"], "qЖ")
        self.assertEqual(self.app.current_path, "/tasks")
        self.assertIn("No matches", self.app.render())
        self.app.dispatch("esc")
        self.assertEqual(self.app.focused.key, "task_actions")
        self.app.dispatch("/")
        self.app.dispatch("ctrl+u")
        self.app.dispatch("enter")
        self.assertEqual(self.app.focused.key, "tasks")
        self.assertEqual(self.app.storage["query"], "")

    def test_filters_sorting_and_adding_are_real_state_changes(self):
        self.app.navigator.go("/tasks")
        self.app.dispatch("f")
        self.assertEqual(self.app.storage["filter"], "Open")
        self.app.dispatch("f")
        self.assertEqual(self.app.storage["filter"], "Done")
        self.app.dispatch("o")
        self.assertEqual(self.app.storage["sort"], "Title")
        self.app.dispatch("a")
        self.assertEqual(len(self.app.storage["tasks"]), 13)
        self.assertEqual(self.app.storage["filter"], "All")
        self.assertIn("New idea #13", [task["title"] for task in self.app.storage["tasks"]])

    def test_delete_returns_to_list_and_clamps_selection(self):
        self.app.navigator.go("/tasks")
        self.app.dispatch("end")
        self.app.dispatch("enter")
        self.app.dispatch("down")
        self.app.dispatch("down")
        self.app.dispatch("enter")
        self.assertEqual(self.app.current_path, "/tasks")
        self.assertEqual(len(self.app.storage["tasks"]), 11)
        self.assertNotIn("Ship a dependency-free demo", [task["title"] for task in self.app.storage["tasks"]])
        self.assertIn("> [ ] Handle a worker error", strip_ansi(self.app.render()))

    def test_appearance_preview_has_independent_focus_and_skips_disabled(self):
        self.app.navigator.go("/appearance")
        self.app.dispatch("enter")
        self.assertEqual(self.app.storage["palette"], "Ember")
        self.app.dispatch("tab")
        self.assertEqual(self.app.focused.key, "preview")
        self.app.dispatch("j")
        self.app.dispatch("enter")
        self.assertEqual(self.app.storage["notice"], "Disabled items are skipped.")
        self.app.dispatch("shift+tab")
        self.assertEqual(self.app.focused.key, "settings")

    def test_empty_list_still_has_working_controls(self):
        self.app.storage["tasks"].clear()
        self.app.navigator.go("/tasks")
        self.assertEqual(self.app.focused.key, "search")
        self.app.dispatch("esc")
        self.assertEqual(self.app.focused.key, "task_actions")
        self.app.dispatch("a")
        self.app.focus("tasks")
        self.assertIsInstance(self.app.focused, Menu)
        self.assertIn("New idea #13", self.app.render())

    def test_each_app_has_independent_mutable_demo_data(self):
        other = create_app()
        self.app.storage["tasks"][0]["done"] = True
        self.app.storage["tasks"].clear()
        self.assertEqual(len(other.storage["tasks"]), 12)
        self.assertFalse(other.storage["tasks"][0]["done"])

    def test_sort_keeps_the_same_task_selected_by_key(self):
        self.app.navigator.go("/tasks")
        self.app.dispatch("down")
        self.app.dispatch("down")
        self.app.dispatch("o")
        self.app.dispatch("enter")
        self.assertEqual(self.app.storage["selected_task"], 3)

    def test_all_pages_fit_80_by_24_with_all_appearance_options(self):
        self.app.storage["selected_task"] = 1
        self.app.storage["height"] = 7
        self.app.storage["pointer"] = "-> "
        for palette in PALETTES:
            self.app.storage["palette"] = palette
            for path in ("/", "/tasks", "/task", "/task/edit", "/appearance", "/lab", "/help"):
                with self.subTest(palette=palette, path=path):
                    self.app.navigator.go(path)
                    lines = strip_ansi(self.app.render()).splitlines()
                    self.assertLessEqual(len(lines), 24)
                    self.assertTrue(all(len(line) < 80 for line in lines))

    def test_network_requests_finish_after_leaving_the_lab(self):
        left_lab = threading.Event()
        record = {"id": 42, "title": "Public task", "completed": True}
        body = json.dumps([record, record]).encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if not left_lab.wait(3):
                    self.send_error(500)
                elif self.path == "/missing":
                    self.send_error(404)
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(left_lab.set)

        base_url = f"http://127.0.0.1:{server.server_port}"
        endpoints = patch.multiple("main", TASKS_URL=base_url + "/tasks", ERROR_URL=base_url + "/missing")
        endpoints.start()
        self.addCleanup(endpoints.stop)

        for fail in (False, True):
            with self.subTest(fail=fail):
                left_lab.clear()
                app = create_app()
                (task,) = app.tasks
                app.navigator.go("/lab")
                if fail:
                    app.dispatch("down")

                def on_read(timeout):
                    if app.current_path == "/":
                        left_lab.set()
                        if task.running:
                            time.sleep(timeout)
                        else:
                            app.stop()

                terminal = FakeTerminal(["enter", "h"] + [None] * 100, on_read=on_read)
                self.assertEqual(app.run(terminal=terminal), 0)
                self.assertEqual(app.current_path, "/")
                self.assertTrue(any("Downloading public tasks" in frame for frame in terminal.frames))
                self.assertTrue(terminal.exited)
                imported = [record for record in app.storage["tasks"] if "remote_id" in record]
                if fail:
                    self.assertEqual(task.state, "error")
                    self.assertIn("HTTP Error 404", app.storage["notice"])
                    self.assertEqual(imported, [])
                else:
                    self.assertEqual(task.state, "success")
                    self.assertEqual(app.storage["imported"], 1)
                    self.assertEqual(imported, [{"id": 13, "remote_id": 42, "title": "Public task", "done": True}])


if __name__ == "__main__":
    unittest.main()
