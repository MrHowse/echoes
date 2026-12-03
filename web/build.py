"""Inline web/engine.js into web/app.html -> web/dist/contested-echoes.html.

  python web/build.py
"""

from pathlib import Path

HERE = Path(__file__).parent
html = (HERE / "app.html").read_text()
engine = (HERE / "engine.js").read_text()
out = HERE / "dist" / "contested-echoes.html"
out.parent.mkdir(exist_ok=True)
out.write_text(html.replace("/*__ENGINE__*/", engine))
print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
