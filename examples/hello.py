from black_rainbow import BlackRainbow, Menu, Page, Text

app = BlackRainbow()


@app.page("/")
def home() -> Page:
    return Page(Text("Hello, terminal!"), Menu({"Exit": app.stop}))


if __name__ == "__main__":
    raise SystemExit(app.run())
