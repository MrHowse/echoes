"""Shared page theme: fonts inlined, markers refreshed in place, every page carries it."""

import pytest

from echoes.server import board_html, new_game_form
from echoes.webtheme import WEB, inline_theme, theme_block


def test_block_inlines_both_fonts_and_the_picker():
    block = theme_block()
    assert block.count("data:font/woff2;base64,") == 2
    assert "url(fonts/" not in block
    assert "data-skin-picker" in block and "race-condition-skin" in block


def test_inlining_replaces_rather_than_nests():
    once = inline_theme("<p>a</p><!--theme--><!--/theme--><p>b</p>")
    twice = inline_theme(once)
    assert once == twice
    assert once.count("<!--theme-->") == 1


def test_page_without_marker_is_an_error():
    with pytest.raises(ValueError):
        inline_theme("<p>no marker</p>")


def test_every_skin_defines_every_token():
    css = (WEB / "theme.css").read_text()
    tokens = ["--bg", "--panel", "--card", "--line", "--fg", "--muted", "--faint", "--accent", "--btn", "--btn-fg",
              "--kw", "--fn", "--str", "--num", "--com", "--var", "--type", "--tag",
              "--A", "--B", "--C", "--D", "--E", "--ok", "--bad", "--warn"]
    for skin in ["github-light", "github-dark", "solarized-light", "solarized-dark", "vscode-light", "vscode-dark", "xcode-light"]:
        rule = css.split(f"[data-skin={skin}]", 1)[1].split("}", 1)[0]
        missing = [t for t in tokens if f"{t}:" not in rule]
        assert not missing, (skin, missing)


def test_served_pages_carry_the_theme():
    assert b"data:font/woff2;base64," in new_game_form()
    page = board_html("A" * 24)
    assert b"<!--theme--><style>" in page and b"Monaspace Neon" in page
