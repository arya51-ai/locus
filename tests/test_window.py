import unittest

from locus.window import open_ui


class FakeWebview:
    def __init__(self) -> None:
        self.created = []
        self.started = False

    def create_window(self, title, url, **kwargs):
        self.created.append((title, url, kwargs))
        return "window"

    def start(self):
        self.started = True


class WindowTests(unittest.TestCase):
    def test_native_opens_webview(self) -> None:
        fake = FakeWebview()
        opened = []
        kind = open_ui(
            "http://127.0.0.1:8765/",
            native=True,
            browser_open=opened.append,
            import_webview=lambda: fake,
        )
        self.assertEqual(kind, "native")
        self.assertEqual(fake.created[0][:2], ("Locus", "http://127.0.0.1:8765/"))
        self.assertTrue(fake.started)
        self.assertEqual(opened, [])

    def test_missing_webview_falls_back_to_browser(self) -> None:
        opened = []

        def boom():
            raise ImportError("no webview")

        kind = open_ui(
            "http://127.0.0.1:8765/",
            native=True,
            browser_open=opened.append,
            import_webview=boom,
        )
        self.assertEqual(kind, "browser")
        self.assertEqual(opened, ["http://127.0.0.1:8765/"])

    def test_browser_mode_skips_webview(self) -> None:
        opened = []
        kind = open_ui(
            "http://127.0.0.1:8765/",
            native=False,
            browser_open=opened.append,
            import_webview=lambda: (_ for _ in ()).throw(AssertionError("should not import")),
        )
        self.assertEqual(kind, "browser")
        self.assertEqual(opened, ["http://127.0.0.1:8765/"])


if __name__ == "__main__":
    unittest.main()
