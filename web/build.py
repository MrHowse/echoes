"""Build the self-contained pages.

  python web/build.py

- web/app.html + web/engine.js + theme -> web/dist/contested-echoes.html
- refreshes the inlined theme inside each page in docs/guide/ (in place): the rules guide
  and the welcome page for friends helping with the design
"""

import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from echoes.webtheme import inline_theme  # noqa: E402

html = (HERE / "app.html").read_text(encoding="utf-8")
engine = (HERE / "engine.js").read_text(encoding="utf-8")
out = HERE / "dist" / "contested-echoes.html"
out.parent.mkdir(exist_ok=True)
out.write_text(inline_theme(html).replace("/*__ENGINE__*/", engine), encoding="utf-8")
print(f"wrote {out} ({out.stat().st_size // 1024} KB)")

for guide in sorted((HERE.parent / "docs" / "guide").glob("*.html")):
    if "<!--theme-->" in guide.read_text(encoding="utf-8"):
        guide.write_text(inline_theme(guide.read_text(encoding="utf-8")), encoding="utf-8")
        print(f"refreshed theme in {guide} ({guide.stat().st_size // 1024} KB)")
