# BlackRainbow

Build keyboard-driven terminal apps with plain Python functions. Declare pages with `@app.page`, return components such as `Text` and `Menu`, and let BlackRainbow handle input, focus, and rendering.

Requires Python 3.10 or newer. Runs on Windows, Linux, and macOS with zero runtime dependencies.

## Quick start

Install from PyPI.

```sh
python -m pip install black-rainbow
```

From a source checkout, use `python -m pip install .`.

Save this as `hello.py` and run `python hello.py` in a terminal. Press Enter to choose **Exit**, or press Ctrl+C at any time.

```python
from black_rainbow import BlackRainbow, Menu, Page, Text

app = BlackRainbow()


@app.page("/")
def home() -> Page:
    return Page(Text("Hello, terminal!"), Menu({"Exit": app.stop}))


if __name__ == "__main__":
    raise SystemExit(app.run())
```

```text
Hello, terminal!
-> Exit
```

## Examples

Run these from the root of the source checkout.

| Command | Example |
| --- | --- |
| `python -m examples.hello` | One page with a greeting and an action. [Source](https://github.com/justflade/black-rainbow/blob/master/examples/hello.py) |
| `python main.py` | BlackRainbow Studio with a searchable task board, editable records, themes, and a network lab. The lab requests public sample data only when you choose a download action. [Source](https://github.com/justflade/black-rainbow/blob/master/main.py) |

## Documentation

- [User guide](https://github.com/justflade/black-rainbow/blob/master/docs/guide.md) for navigation, shared state, text fields, background tasks, and testing.
- [API reference](https://github.com/justflade/black-rainbow/blob/master/docs/api.md) for components, lifecycle methods, and keyboard controls.

## License

BlackRainbow is released under the [MIT License](https://github.com/justflade/black-rainbow/blob/master/LICENSE).
