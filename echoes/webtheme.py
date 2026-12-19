"""Shared look for every page: web/theme.css + web/theme.js, with the Monaspace fonts inlined.

Pages carry a marker pair; `inline_theme` fills (or refreshes) whatever is between them:

    <!--theme--><!--/theme-->

so a built page stays a single self-contained file (the board artifact, the guide, the
server's pages) and re-running the build replaces an older copy instead of nesting it.
"""

from __future__ import annotations

import base64
import re
from functools import lru_cache
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
MARK = re.compile(r"<!--theme-->.*?<!--/theme-->", re.S)


@lru_cache(maxsize=1)
def theme_css() -> str:
    """web/theme.css with both fonts inlined as data URLs."""
    css = (WEB / "theme.css").read_text(encoding="utf-8")
    for name in ("monaspace-neon", "monaspace-radon"):
        data = base64.b64encode((WEB / "fonts" / f"{name}.woff2").read_bytes()).decode()
        css = css.replace(f"url(fonts/{name}.woff2)", f"url(data:font/woff2;base64,{data})")
    return css


@lru_cache(maxsize=1)
def theme_block() -> str:
    css = theme_css()
    js = (WEB / "theme.js").read_text(encoding="utf-8")
    return f"<!--theme--><style>\n{css}</style>\n<script>\n{js}</script><!--/theme-->"


def inline_theme(html: str) -> str:
    if not MARK.search(html):
        raise ValueError("page has no <!--theme--><!--/theme--> marker")
    block = theme_block()
    return MARK.sub(lambda _m: block, html, count=1)


def inline_board() -> str:
    """Use the same self-contained board for the offline build and online seats."""
    html = inline_theme((WEB / "app.html").read_text(encoding="utf-8"))
    engine = (WEB / "engine.js").read_text(encoding="utf-8")
    return html.replace('<script src="engine.js"></script>', f"<script>\n{engine}\n</script>")
