from __future__ import annotations

import webbrowser
from typing import Any, Callable


ImportFn = Callable[[], Any]
BrowserFn = Callable[[str], Any]


def open_ui(
    url: str,
    native: bool = True,
    browser_open: BrowserFn | None = None,
    import_webview: ImportFn | None = None,
) -> str:
    """Open Locus. Prefer a native window; fall back to the default browser."""
    opener = browser_open or webbrowser.open
    if not native:
        opener(url)
        return "browser"

    try:
        webview = import_webview() if import_webview is not None else __import__("webview")
    except ImportError:
        opener(url)
        return "browser"

    webview.create_window(
        "Locus",
        url,
        width=1180,
        height=760,
        min_size=(880, 560),
        text_select=True,
    )
    webview.start()
    return "native"
