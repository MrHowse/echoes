"""Print-and-play kit for Race Condition: HTML pages sized in millimetres, one set per paper size.

    python -m echoes.pnp                 # HTML into web/dist/pnp/, PDFs into print/ (needs Node + Playwright)
    python -m echoes.pnp --html-only     # just the HTML; print it from a browser instead

Three documents per paper size (A4 and US Letter):
- cards:  instruction deck, program deck, player aids and every token. Print DOUBLE-SIDED,
          flip on the LONG edge. Each front page is followed by its back page, with the
          backs mirrored left to right so they land behind their fronts.
- boards: virus boards, the CPU board and the tracks. Print single-sided.
- rules:  the rulebook, including setup with physical pieces.

Light ink: white paper, coloured text and outlines, small tinted areas only.
Colours are the GitHub Light tokens from web/theme.css, and the fonts are the same
Monaspace Neon (code) and Radon (comments) as the board and the guide.
"""

from __future__ import annotations

import argparse
import html
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .cards import PROGRAM_DECK, RACE_DECK
from .webtheme import WEB, theme_css

ROOT = WEB.parent
PAPER = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}
PAPER_NAME = {"a4": "A4", "letter": "US Letter"}

CARD_W, CARD_H = 63.0, 88.0      # poker size, fits standard sleeves
GUTTER = 2.0                     # between cut pieces: room for duplex misregistration
BLEED = 1.0                      # tinted backgrounds run this far past the cut line

SEATS = "ABCDE"
# Printed on every card next to its number, so expansion cards can be told apart and sorted
# back out (docs/EXPANSIONS.md). An expansion gets its own code.
SET_CODE = "core"
SHAPES = dict(A="circle", B="square", C="triangle", D="diamond", E="hexagon",
              F="star")   # F: reserved for a 6th seat (expansion); not printed yet

# ---------------------------------------------------------------------------
# Game content
# ---------------------------------------------------------------------------

BONUS_PER_BIT = 4

# What each instruction does when loaded: (call, comment, colour token).
CARD_TEXT = {
    "ADD": ("score(+1)", "+1 VP for you, now.", "--tag"),
    "FORK": ("fork()", "Move 1 lock from your to_earn pile to ready. Yours for good.", "--num"),
    "FETCH": ("fetch(1)", "Draw 1 card (hand limit 7).", "--str"),
    "LOCK": ("place_locks(2)", "After its usual lock, place up to 2 more of your ready locks on any "
             "cards except stack[0]. This card counts.", "--var"),
    "NOP": ("nop(target)", "End of turn: one card in the stack moves 1 place back.", "--fn"),
    "JMP": ("jmp(target)", "End of turn: one card in the stack moves 1 place forward.", "--fn"),
    "XCHG": ("xchg(a, b)", "End of turn: two cards in the stack swap places.", "--fn"),
    "KILL": ("kill(target)", "End of turn: remove 2 rival locks from one card (not stack[0]). "
             "They go back to their owners.", "--kw"),
    "DATA": ("/* no instruction */", "Pure data: three lit pips.", "--com"),
}


@dataclass(frozen=True)
class Card:
    name: str
    data: int
    copy: int      # 1..count within its type
    number: int    # 1..44 across the deck


def instruction_cards() -> list[Card]:
    out, n = [], 0
    for ct in RACE_DECK:
        for i, d in enumerate(ct.data):
            n += 1
            out.append(Card(ct.name, d, i + 1, n))
    return out


def bits(x: int) -> int:
    return bin(x).count("1")


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    """One cut piece: position of its trim box in mm, its front and (optional) back HTML."""
    x: float
    y: float
    w: float
    h: float
    front: str
    back: str | None = None
    cls: str = ""


def grid(paper: str, w: float, h: float, gutter: float = GUTTER) -> list[tuple[float, float]]:
    """Trim-box origins for as many w x h pieces as fit, centred on the page."""
    pw, ph = PAPER[paper]
    cols = int((pw - 10 + gutter) // (w + gutter))
    rows = int((ph - 10 + gutter) // (h + gutter))
    x0 = (pw - (cols * w + (cols - 1) * gutter)) / 2
    y0 = (ph - (rows * h + (rows - 1) * gutter)) / 2
    return [(x0 + c * (w + gutter), y0 + r * (h + gutter)) for r in range(rows) for c in range(cols)]


def mirror_x(paper: str, item: Item) -> float:
    """Where a back must sit so it lands behind its front after a long-edge flip."""
    return PAPER[paper][0] - item.x - item.w


def place(item: Item, side: str, paper: str) -> str:
    x = item.x if side == "front" else mirror_x(paper, item)
    body = item.front if side == "front" else item.back
    if body is None:
        return ""
    b = BLEED
    return (f'<div class="it {item.cls} {side}" style="left:{x - b:.2f}mm;top:{item.y - b:.2f}mm;'
            f'width:{item.w + 2 * b:.2f}mm;height:{item.h + 2 * b:.2f}mm;padding:{b}mm">{body}</div>')


def crop_marks(paper: str, items: list[Item]) -> str:
    """Short cut marks in the page margin, in line with every trim edge."""
    pw, ph = PAPER[paper]
    xs = sorted({round(v, 2) for it in items for v in (it.x, it.x + it.w)})
    ys = sorted({round(v, 2) for it in items for v in (it.y, it.y + it.h)})
    top = min(it.y for it in items)
    bottom = max(it.y + it.h for it in items)
    left = min(it.x for it in items)
    right = max(it.x + it.w for it in items)
    out = []
    for x in xs:
        out.append(f'<i class="cm" style="left:{x:.2f}mm;top:0;width:0;height:{max(top - 1.5, 0):.2f}mm"></i>')
        out.append(f'<i class="cm" style="left:{x:.2f}mm;top:{bottom + 1.5:.2f}mm;width:0;height:{ph - bottom - 1.5:.2f}mm"></i>')
    for y in ys:
        out.append(f'<i class="cm" style="top:{y:.2f}mm;left:0;height:0;width:{max(left - 1.5, 0):.2f}mm"></i>')
        out.append(f'<i class="cm" style="top:{y:.2f}mm;left:{right + 1.5:.2f}mm;height:0;width:{pw - right - 1.5:.2f}mm"></i>')
    return "".join(out)


def page(paper: str, inner: str, label: str = "", cls: str = "") -> str:
    lab = f'<div class="plabel c">{label}</div>' if label else ""
    return f'<section class="page {cls}">{inner}{lab}</section>'


def duplex_sheet(paper: str, items: list[Item], label: str, marks: bool = True) -> list[str]:
    """A front page and its mirrored back page."""
    m = crop_marks(paper, items) if marks else ""
    front = page(paper, m + "".join(place(i, "front", paper) for i in items), f"// {label} · front")
    back = page(paper, "".join(place(i, "back", paper) for i in items), f"// {label} · back (print on the reverse)")
    return [front, back]


# ---------------------------------------------------------------------------
# Small pieces of markup
# ---------------------------------------------------------------------------

e = html.escape


def pips(d: int, size: str = "") -> str:
    return "".join(f'<span class="pip{" on" if d & w else ""}"><i></i><b>{w}</b></span>' for w in (8, 4, 2, 1))


def mini_pips(d: int) -> str:
    return "".join(f'<i class="{"on" if d & w else ""}"></i>' for w in (8, 4, 2, 1))


def tiles(v: int, diff: int = 0) -> str:
    return "".join(f'<span class="tl{" on" if v & w else ""}{" fl" if diff & w else ""}">{1 if v & w else 0}</span>'
                   for w in (8, 4, 2, 1))


def shape_svg(seat: str, size: float, letter: bool = True, fill: bool = True) -> str:
    """A seat's shape in its colour (shapes keep seats apart without relying on colour)."""
    col = f"var(--{seat})"
    f = f'fill="{col}" fill-opacity=".14"' if fill else 'fill="none"'
    s = f'stroke="{col}" stroke-width="5"'
    shp = {
        "circle": f'<circle cx="50" cy="50" r="44" {f} {s}/>',
        "square": f'<rect x="8" y="8" width="84" height="84" rx="6" {f} {s}/>',
        "triangle": f'<path d="M50 6 L95 90 L5 90 Z" {f} {s} stroke-linejoin="round"/>',
        "diamond": f'<path d="M50 4 L96 50 L50 96 L4 50 Z" {f} {s} stroke-linejoin="round"/>',
        "hexagon": f'<path d="M27 8 L73 8 L96 50 L73 92 L27 92 L4 50 Z" {f} {s} stroke-linejoin="round"/>',
        "star": f'<path d="M50 4 L61 37 L96 37 L68 58 L78 92 L50 72 L22 92 L32 58 L4 37 L39 37 Z" {f} {s} stroke-linejoin="round"/>',
    }[SHAPES[seat]]
    ty = {"triangle": 66, "star": 57}.get(SHAPES[seat], 50)
    txt = (f'<text x="50" y="{ty}" text-anchor="middle" dominant-baseline="central" font-size="46" '
           f'font-weight="800" fill="{col}" font-family="Monaspace Neon, monospace">{seat}</text>') if letter else ""
    return f'<svg viewBox="0 0 100 100" style="width:{size}mm;height:{size}mm">{shp}{txt}</svg>'


def hex_rain(seed: int, rows: int, cols: int, alphabet: str = "0123456789ABCDEF") -> str:
    """Faint decorative digits for card backs (deterministic)."""
    out, x = [], seed * 2654435761 % 2**32
    for _ in range(rows):
        line = []
        for _ in range(cols):
            x = (1103515245 * x + 12345) % 2**31
            line.append(alphabet[(x >> 16) % len(alphabet)])
        out.append(" ".join(line))
    return "<br>".join(out)


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def instruction_front(c: Card) -> str:
    call, text, col = CARD_TEXT[c.name]
    timing = "end of turn" if c.name in ("NOP", "JMP", "XCHG", "KILL") else ("" if c.name == "DATA" else "when loaded")
    return f'''<div class="card ins" style="--tc:var({col})">
  <div class="hd"><span class="nm">{c.name}</span><span class="mp">{mini_pips(c.data)}<b>0x{c.data:X}</b></span></div>
  <div class="sig">{e(call)}</div>
  {f'<div class="when c">// {timing}</div>' if timing else ''}
  <div class="tx">{e(text)}</div>
  <div class="wm">0x{c.data:X}</div>
  <div class="data"><div class="dl"><span class="v">data</span> = <span class="n">0x{c.data:X}</span>
    <span class="c">// bank +{bits(c.data)}</span></div><div class="pips">{pips(c.data)}</div></div>
  <div class="ft c">// {SET_CODE} {c.number:02d}/44</div>
</div>'''


def instruction_back() -> str:
    return f'''<div class="card back ib"><div class="rain">{hex_rain(7, 26, 13)}</div>
  <div class="mid"><div class="br">{{ }}</div><div class="bt">race_condition</div><div class="c">/* instruction */</div></div></div>'''


def program_front(i: int, inp: int, out: int) -> str:
    diff = inp ^ out
    nb = bits(diff)
    flips = " ".join(str(w) for w in (8, 4, 2, 1) if diff & w)
    return f'''<div class="card prog">
  <div class="hd"><span class="nm">program</span><span class="bonus">+{BONUS_PER_BIT * nb} VP</span></div>
  <div class="c">/* secret: keep face down by your board */</div>
  <div class="pg">
    <div class="row lbls"><span></span><span class="w"><b>8</b><b>4</b><b>2</b><b>1</b></span><span></span></div>
    <div class="row"><span class="k">input</span><span class="w">{tiles(inp)}</span><span class="n">0x{inp:X}</span></div>
    <div class="arrow">-></div>
    <div class="row"><span class="k">output</span><span class="w">{tiles(out, diff)}</span><span class="n">0x{out:X}</span></div>
  </div>
  <div class="tx"><span class="f">flip</span>({flips}) <span class="c">// {BONUS_PER_BIT} VP per bit</span></div>
  <div class="tx c">// Set your register to the input. When it equals the output, show this card and score.</div>
  <div class="ft c">// {SET_CODE} P{i:02d}/40</div>
</div>'''


def program_back() -> str:
    return f'''<div class="card back pb"><div class="rain">{hex_rain(3, 26, 13, "01")}</div>
  <div class="mid"><div class="br">/* */</div><div class="bt">program</div><div class="c">/* secret */</div></div></div>'''


def aid_front() -> str:
    return '''<div class="card aid">
  <div class="hd"><span class="nm">your_turn()</span></div>
  <div class="c">// do exactly ONE:</div>
  <dl>
    <dt>load(card)</dt><dd>Play it and do its instruction. It goes to the back of the stack with your pid tag and 1 ready lock.</dd>
    <dt>fetch(2)</dt><dd>Draw 2 cards. Hand limit 7.</dd>
    <dt>place_locks(2)</dt><dd>Put 1 or 2 ready locks on any cards except stack[0].</dd>
  </dl>
  <div class="c">// pass only if you can do none of these</div>
  <div class="hd2">round()</div>
  <div class="tx">Order: most VP first; ties: nearest the boot, clockwise. Everyone takes a turn, then everyone again. 6 rounds.</div>
</div>'''


def aid_back() -> str:
    return '''<div class="card aid">
  <div class="hd"><span class="nm">end_of_turn()</span></div>
  <ol>
    <li>NOP, JMP, XCHG or KILL loaded this turn acts.</li>
    <li><b>if</b> stack.length == 6: stack[0] runs.<br>
      <span class="c">most locks captures · tie with the loader: loader · tie without: data lost · no locks: loader</span></li>
    <li>Every lock on it goes home, the pid tag too. Card to discard.</li>
    <li>Capturer: <span class="f">execute</span> (flip tiles under lit pips) <b>or</b> <span class="f">bank</span> (+1 VP per lit pip).</li>
    <li>register == output: show the program, score it, draw a new one, set the register to its input.</li>
  </ol>
</div>'''


def title_front() -> str:
    return '''<div class="card title">
  <div class="tt">race_condition()</div>
  <div class="c">/* rival viruses race to hijack a CPU */</div>
  <div class="tx">2-5 players · 45-60 min</div>
  <div class="tx">This card is not part of the deck. Read the rulebook to start.</div>
  <div class="c">// v1 print-and-play</div>
</div>'''


def title_back() -> str:
    return '''<div class="card back tb"><div class="mid"><div class="br">#</div><div class="bt">readme</div>
  <div class="c">/* not part of the deck */</div></div></div>'''


def card_sheets(paper: str) -> list[list[Item]]:
    slots = grid(paper, CARD_W, CARD_H)
    per = len(slots)
    pieces: list[tuple[str, str]] = [(instruction_front(c), instruction_back()) for c in instruction_cards()]
    pieces += [(title_front(), title_back())]
    while len(pieces) % per:
        pieces.append((title_front(), title_back()))
    progs: list[tuple[str, str]] = [(program_front(i + 1, a, b), program_back()) for i, (a, b) in enumerate(PROGRAM_DECK)]
    progs += [(aid_front(), aid_back())] * len(SEATS)
    while len(progs) % per:
        progs.append((aid_front(), aid_back()))
    sheets = []
    for group in (pieces, progs):
        for k in range(0, len(group), per):
            sheets.append([Item(x, y, CARD_W, CARD_H, f, b, "cd") for (x, y), (f, b) in zip(slots, group[k:k + per])])
    return sheets


# ---------------------------------------------------------------------------
# Tokens (also duplex: register tiles have a 1 and a 0 side, VP markers a +40 side)
# ---------------------------------------------------------------------------

def token_sheet(paper: str) -> tuple[list[Item], str]:
    pw, ph = PAPER[paper]
    width = 190.0
    x0 = (pw - width) / 2
    y = 14.0 if ph > 290 else 10.0
    items: list[Item] = []
    labels: list[str] = []

    def row(n: int, w: float, h: float, make, y0: float) -> float:
        per = int((width + GUTTER) // (w + GUTTER))
        for k in range(n):
            r, c = divmod(k, per)
            f, b, cls = make(k)
            items.append(Item(x0 + c * (w + GUTTER), y0 + r * (h + GUTTER), w, h, f, b, cls))
        rows = -(-n // per)
        return y0 + rows * (h + GUTTER)

    def label(text: str, y0: float) -> float:
        labels.append(f'<div class="tlabel" style="left:{x0:.2f}mm;top:{y0:.2f}mm">{text}</div>')
        return y0 + 5.0

    y = label('<span class="v">register_tiles</span> <span class="c">// 4 per player + 4 spare · front 1 (lit), back 0 (dark)</span>', y)
    y = row(24, 18, 18, lambda k: ('<div class="tile on">1</div>', '<div class="tile">0</div>', "tk"), y) + 2
    y = label('<span class="v">locks</span> <span class="c">// 10 per player + 2 spare · same both sides</span>', y)
    for s in SEATS:
        y = row(12, 14, 14, lambda k, s=s: (f'<div class="tok">{shape_svg(s, 12)}</div>',) * 2 + ("tk",), y)
    y += 2
    y = label('<span class="v">pid_tags</span> <span class="c">// 7 per player + 1 spare · one on each card you load</span>', y)
    for s in SEATS:
        pid = f'<div class="pid" style="--pc:var(--{s})">{shape_svg(s, 7, letter=False)}<span>pid {s}</span></div>'
        y = row(8, 22, 11, lambda k, pid=pid: (pid, pid, "tk"), y)
    y += 2
    y = label('<span class="v">markers</span> <span class="c">// score markers (back: +40) · boot · round · pass</span>', y)

    def marker(k: int):
        if k < 5:
            s = SEATS[k]
            return (f'<div class="vpm" style="--pc:var(--{s})"><span>score</span><b>{s}</b></div>',
                    f'<div class="vpm" style="--pc:var(--{s})"><span>score</span><b>{s}</b><span>+40</span></div>', "tk")
        word = ["boot", "round", "pass 1"][k - 5]
        back = ["boot", "round", "pass 2"][k - 5]
        return (f'<div class="mk">{word}</div>', f'<div class="mk">{back}</div>', "tk")
    y = row(8, 14, 14, marker, y)
    return items, "".join(labels)


def duplex_test(paper: str) -> list[str]:
    """One sheet to check how far the printer shifts the back."""
    cross = ('<div class="cross"><i class="h"></i><i class="v"></i>'
             '<div class="sq s1"></div><div class="sq s2"></div><div class="sq s3"></div></div>')
    note = ('<div class="testnote"><b>duplex_test()</b><br><span class="c">// Print this sheet double-sided, '
            'flip on long edge, then hold it up to a light. The squares are 1, 2 and 3 mm out from the cross, '
            'so count how many squares apart the front and back crosses are. Up to 2 mm is fine: '
            'the cards have room for it.</span></div>')
    items = []
    for k, (x, y) in enumerate(grid(paper, CARD_W, CARD_H)):
        extra = note if k == 4 else ""
        items.append(Item(x, y, CARD_W, CARD_H, f'<div class="tst">{cross}<div class="tc c">front</div>{extra}</div>',
                          f'<div class="tst">{cross}<div class="tc c">back</div></div>', "test"))
    return [page(paper, "".join(place(i, "front", paper) for i in items), "// duplex test · front"),
            page(paper, "".join(place(i, "back", paper) for i in items), "// duplex test · back")]


# ---------------------------------------------------------------------------
# Boards (single-sided)
# ---------------------------------------------------------------------------

HEX_TABLE = "".join(f'<span><b>{v:X}</b>{v:04b}</span>' for v in range(16))


def virus_board(seat: str, h: float) -> str:
    return f'''<div class="board" style="--pc:var(--{seat});height:{h:.1f}mm">
  <div class="bh">{shape_svg(seat, 9)}<span class="bn">virus_{seat}</span><span class="c">// your board: everything here is public except your program</span></div>
  <div class="bb">
    <div class="col1">
      <div class="slot cardslot"><span class="v">program</span><span class="c">/* face down */</span></div>
      <div class="done"><span class="v">done[]</span> <span class="c">// completed programs, face up (tie-break)</span></div>
    </div>
    <div class="col2">
      <div class="reg"><div class="lb"><span class="v">register</span> <span class="c">// set to your program's input</span></div>
        <div class="rslots">{"".join(f'<div class="rs"><b>{w}</b><div class="sq"></div></div>' for w in (8, 4, 2, 1))}</div>
        <div class="hext">{HEX_TABLE}</div></div>
      <div class="zone ready"><span class="v">locks.ready</span> <span class="c">// start with 5</span></div>
      <div class="zone earn"><span class="v">locks.to_earn</span> <span class="c">// start with 5 · FORK moves 1 to ready</span>
        <div class="circ">{"<i></i>" * 5}</div></div>
      <div class="zone pids"><span class="v">pid_tags</span> <span class="c">// 7 · one goes on each card you load</span></div>
    </div>
  </div>
</div>'''


def cpu_board(h: float) -> str:
    return f'''<div class="board cpu" style="--pc:var(--fg);height:{h:.1f}mm">
  <div class="bh"><span class="bn">cpu</span><span class="c">// the stack runs from here: stack[0] next to the CPU, stack[5] at the back</span></div>
  <div class="bb">
    <div class="col1"><div class="slot cardslot"><span class="v">stack[0]</span><span class="c">/* frozen: no new locks, no KILL */</span></div></div>
    <div class="col2"><div class="lb"><span class="f">end_of_turn</span>()</div>
      <ol>
        <li>A NOP, JMP, XCHG or KILL loaded this turn acts now.</li>
        <li><b>if</b> the stack holds 6 cards: stack[0] executes.</li>
        <li>Most locks on it captures it. Tied, and the loader (pid tag) is in the tie: the loader. Tied without the loader: nobody, data lost. No locks at all: the loader.</li>
        <li>All its locks and its pid tag go home. The card goes to the discard pile.</li>
        <li>The capturer executes it (flip tiles under lit pips) or banks it (+1 VP per lit pip).</li>
      </ol>
      <div class="c">// game end: after round 6, every card left in the stack executes, front to back</div>
    </div>
  </div>
</div>'''


def tracks_page(paper: str) -> str:
    pw, ph = PAPER[paper]
    score = "".join(f'<div class="sc{" five" if v % 5 == 0 else ""}"><b>{v}</b><span>0x{v:X}</span></div>' for v in range(40))
    rounds = "".join(f'<div class="rd"><b>{r}</b><span class="c">round</span></div>' for r in range(1, 7))
    order = "".join(f'<div class="od"><b>{i}</b><span class="c">{"first" if i == 1 else "last" if i == 5 else ""}</span></div>' for i in range(1, 6))
    tabs = "".join(f'<div class="tab"><span>stack[<span class="n">{i}</span>]</span><span class="c">{"// back of the stack" if i == 5 else ""}</span></div>' for i in range(1, 6))
    return f'''<div class="tracks" style="width:{pw - 20:.1f}mm">
  <div class="lb"><span class="v">score</span> <span class="c">// VP track: past 39, flip your marker to +40 and go round again</span></div>
  <div class="score">{score}</div>
  <div class="two">
    <div><div class="lb"><span class="v">round</span> <span class="c">// 6 rounds · pass marker: pass 1, then pass 2</span></div><div class="rounds">{rounds}</div></div>
    <div><div class="lb"><span class="v">scheduler</span> <span class="c">// optional: pid tags in turn order</span></div><div class="order">{order}</div></div>
  </div>
  <div class="lb"><span class="v">stack_tabs</span> <span class="c">// cut out; lay one under each card position behind the CPU board</span></div>
  <div class="tabs">{tabs}</div>
  <div class="lb"><span class="v">hex</span> <span class="c">// every value a register can hold</span></div>
  <div class="hexbig">{HEX_TABLE}</div>
</div>'''


def boards_pages(paper: str) -> list[str]:
    pw, ph = PAPER[paper]
    half = (ph - 16) / 2
    halves = [virus_board(s, half) for s in SEATS] + [cpu_board(half)]
    pages = []
    for k in range(0, 6, 2):
        inner = f'<div class="halves" style="padding:6mm {(pw - 196) / 2:.1f}mm">{halves[k]}<div class="cutline"></div>{halves[k + 1]}</div>'
        pages.append(page(paper, inner, "// boards · single-sided · cut along the dashed line"))
    pages.append(page(paper, f'<div style="padding:8mm 10mm">{tracks_page(paper)}</div>', "// tracks · single-sided"))
    return pages


# ---------------------------------------------------------------------------
# Rulebook (flowing text, the browser paginates it)
# ---------------------------------------------------------------------------

def card_rows() -> str:
    rows = []
    for ct in RACE_DECK:
        call, text, col = CARD_TEXT[ct.name]
        rows.append(f'<tr><td><b style="color:var({col})">{ct.name}</b></td><td>{ct.count}</td>'
                    f'<td><span class="sig">{e(call)}</span><br>{e(text)}</td>'
                    f'<td class="mono">{" ".join(f"{d:X}" for d in ct.data)}</td></tr>')
    return "".join(rows)


def rules_body(paper: str) -> str:
    return f'''
<header class="cover">
  <div class="tt">race_condition()</div>
  <div class="c">/* Rival viruses race to hijack a CPU. Load instructions into a shared program,
  lock the data you need, and rewrite your secret register before anyone else rewrites theirs. */</div>
  <div class="meta">2-5 players · about 45-60 minutes · ages 12+ <span class="c">// times and ages are estimates, not yet playtested on paper</span></div>
</header>

<h2># goal</h2>
<p>Score the most victory points (VP) in 6 rounds. Most points come from completing secret
<b>programs</b>: turning your register's four tiles from the program's input into its output.</p>

<h2># components</h2>
<table class="comp">
<tr><td>44</td><td>instruction cards</td><td class="c">// the deck everyone draws from</td></tr>
<tr><td>40</td><td>program cards</td><td class="c">// 16 worth 4 VP, 24 worth 8 VP</td></tr>
<tr><td>5</td><td>player aid cards</td><td class="c">// your_turn() and end_of_turn()</td></tr>
<tr><td>5</td><td>virus boards</td><td class="c">// one per colour: A circle, B square, C triangle, D diamond, E hexagon</td></tr>
<tr><td>1</td><td>CPU board, 5 stack tabs, tracks sheet</td><td class="c">// score, round, scheduler</td></tr>
<tr><td>24</td><td>register tiles</td><td class="c">// 1 on one side (lit), 0 on the other (dark)</td></tr>
<tr><td>60</td><td>locks</td><td class="c">// 12 per colour, 10 used</td></tr>
<tr><td>40</td><td>pid tags</td><td class="c">// 8 per colour, 7 used: show who loaded a card</td></tr>
<tr><td>8</td><td>markers</td><td class="c">// 5 score markers (+40 on the back), boot, round, pass</td></tr>
</table>
<p class="c">// Any coloured cubes work as locks, and any small coloured markers as pid tags.</p>

<h2># setup</h2>
<ol>
<li>Lay out the tracks sheet and the CPU board. Put the 5 stack tabs in a row behind the CPU board:
  <code>stack[1]</code> nearest, <code>stack[5]</code> furthest. The program stack will grow along this row.</li>
<li>Each player takes a colour: virus board, 10 locks, 7 pid tags, 4 register tiles, a player aid and a score marker.
  Put 5 locks on <code>locks.ready</code> and 5 on <code>locks.to_earn</code>. Score markers go on 0.</li>
<li>Shuffle the instruction deck and deal 5 cards to each player. Hands are secret.</li>
<li>Shuffle the program deck and deal 1 face down to each player. Look at yours, then set your register tiles
  to its <b>input</b>: lit side (1) up where the input shows 1, dark side (0) up where it shows 0.</li>
<li>Round marker on 1, pass marker on <code>pass 1</code>. Give the boot to the first player (A); seats run clockwise A, B, C...</li>
</ol>

<h2># reading bits</h2>
<p>A register is four tiles worth 8, 4, 2 and 1. A card's <b>data</b> is four pips in the same order.
<b>Executing</b> a card means one thing: wherever the card has a lit pip, flip that register tile.
Lit becomes dark, dark becomes lit. No arithmetic needed.</p>
<p>The hex digit (<code>0x0</code> to <code>0xF</code>) is a name for each pattern: add the weights of the lit tiles
(8 + 2 = 10, written <code>0xA</code>). You can play by tiles and pips alone.</p>
<div class="hexbig">{HEX_TABLE}</div>

<h2># a round</h2>
<ol>
<li><b>Scheduler:</b> set the turn order. Most VP goes first, least VP last.
  Tied players go in seat order starting from the boot holder, clockwise. In round 1 everyone has 0,
  so the order is simply clockwise from the boot.</li>
<li><b>Pass 1:</b> each player takes one turn, in that order. <b>Pass 2:</b> everyone takes a second turn, same order.</li>
<li>Pass the boot one seat clockwise and move the round marker on.</li>
</ol>

<h2># your turn: do exactly one</h2>
<h3>load(card)</h3>
<p>Play a card from your hand and do its instruction (see the card list). Then put it at the <b>back</b> of the
stack with one of your <b>pid tags</b> and, if you have one, one of your ready <b>locks</b> on it.
Loading is the only action that can make the CPU run.</p>
<ul>
<li><code>NOP</code>, <code>JMP</code>, <code>XCHG</code> and <code>KILL</code> name their targets now, from the cards already
  in the stack, and act at the end of the turn. You cannot load one without enough targets
  (XCHG needs two cards; KILL needs a card that is not <code>stack[0]</code>).</li>
<li><code>LOCK</code>: after its usual lock, place up to 2 more ready locks on any cards except <code>stack[0]</code>,
  this one included.</li>
</ul>
<h3>fetch(2)</h3>
<p>Draw 2 cards. Your hand can never go above 7. If the deck runs out, shuffle the discard pile to make a new one.</p>
<h3>place_locks(2)</h3>
<p>Put 1 or 2 of your ready locks on any cards in the stack except <code>stack[0]</code>. Both may go on the same card.</p>
<p class="c">// You may pass only when you can do none of these.</p>

<h2># end of every turn: the CPU</h2>
<ol>
<li>A <code>NOP</code>, <code>JMP</code>, <code>XCHG</code> or <code>KILL</code> loaded this turn acts now.</li>
<li>If the stack holds <b>6 cards</b>, <code>stack[0]</code> (the card at the CPU) executes and leaves the stack.</li>
<li>Who captures it: the player with the <b>most locks</b> on it. If players tie for most and the loader (its pid tag)
  is among them, the loader. If they tie and the loader is not among them, nobody: the data is lost.
  A card with no locks at all goes to the loader.</li>
<li>Every lock on it goes back to its owner's <code>locks.ready</code>, the pid tag goes home, and the card goes to the discard pile.</li>
<li>The capturer chooses straight away: <b>execute</b> (flip register tiles under its lit pips) or <b>bank</b> (score 1 VP per lit pip).</li>
</ol>
<p>Slide the remaining cards up so <code>stack[0]</code> is always next to the CPU board.</p>
<div class="box"><b>The pipe.</b> Each turn adds at most one card and an execution removes one. Once the stack is full,
it drops to 5 after each execution and only refills when someone loads. So loading pushes the front card into
the CPU; fetching and placing locks do not.</div>
<div class="box"><b>Locks are borrowed, not spent.</b> They come home when the card they sit on executes, whoever captured it.
<code>stack[0]</code> is frozen: no new locks and no KILL. Win the lock race while a card is still further back.</div>

<h2># programs</h2>
<p>The moment your register equals your program's <b>output</b>, reveal the program and score its bonus:
4 VP per tile it asked you to flip (4 for a one-bit program, 8 for a two-bit one). Keep it face up by your
board (<code>done[]</code>). Draw a new program and set your register to its input.
<span class="c">// If the program deck is ever empty, you get no new program.</span></p>

<h2># game end</h2>
<p>After pass 2 of round 6, every card left in the stack executes, front to back. Each goes to whoever captures
it, who executes or banks as usual.</p>
<p><b>Winner:</b> most VP. Tied: most programs completed. Still tied: most locks in <code>locks.ready</code>.
Still tied: a shared win.</p>

<h2># the cards</h2>
<table class="cards"><tr><th>card</th><th>#</th><th>when loaded</th><th>data on the copies</th></tr>{card_rows()}</table>
<p class="c">// Across the deck: 8 single-pip cards for each tile, 8 two-pip cards, 4 three-pip DATA cards.</p>
<h3>Details</h3>
<ul>
<li><code>NOP</code> moves its target one place back (it can end up behind the card just loaded); on the last card it does nothing.
  <code>JMP</code> moves its target one place forward; on <code>stack[0]</code> it does nothing.</li>
<li><code>KILL</code> removes locks one at a time, each from the rival with the most locks on the target.
  If rivals tie, take from the one nearest clockwise from you. Your own locks are never removed.
  The loader's pid tag stays put.</li>
<li>If a target left the stack before the end of the turn, the instruction does nothing. <span class="c">// rare</span></li>
<li><code>FORK</code> with nothing left in <code>locks.to_earn</code> does nothing. <code>FETCH</code> with 7 cards in hand does nothing.</li>
</ul>

<h2># moments of play</h2>
<p>Names for the steps above, in order. Card text uses them (<code>// when loaded</code>, <code>// end of turn</code>).
<span class="c">// a reference, not new rules</span></p>
<table class="comp moments">
<tr><td><code>start_of_round</code></td><td>the scheduler sets the turn order</td></tr>
<tr><td><code>your_turn</code></td><td>load, fetch or place locks</td></tr>
<tr><td><code>when_loaded</code></td><td>the instruction of the card you load</td></tr>
<tr><td><code>end_of_turn</code></td><td>NOP, JMP, XCHG and KILL act</td></tr>
<tr><td><code>execute</code></td><td>with 6 cards in the stack, <code>stack[0]</code> leaves it</td></tr>
<tr><td><code>capture</code></td><td>the most locks takes the data; locks and pid tag go home</td></tr>
<tr><td><code>decide</code></td><td>the capturer executes or banks</td></tr>
<tr><td><code>program_done</code></td><td>a register equals its program's output: score, new program</td></tr>
<tr><td><code>end_of_round</code></td><td>the boot passes on</td></tr>
<tr><td><code>game_end</code></td><td>the stack empties, the winner is found</td></tr>
</table>

<h2># optional rules</h2>
<p>Two changes you can agree on before the game, alone or together. Both aim at more choice and less guarding
of your own cards. <span class="c">// new in Dec 2026; still being playtested, so they may change</span></p>
<h3>lock-and-load</h3>
<p>When you <b>load</b> a card or <b>fetch</b>, also place <b>1 lock</b> from <code>locks.ready</code> on any card
in the stack except <code>stack[0]</code>, or on the card you are loading. When loading, you need a lock to spare
after the one the card takes.</p>
<h3>secret-locks</h3>
<ul>
<li>Your turn is now <b>load or fetch</b>: there is no place-locks turn.</li>
<li>At <code>start_of_round</code>, after the scheduler sets the order, everyone chooses <b>up to 3 locks</b> to place,
  on any cards except <code>stack[0]</code>, in secret. <span class="c">// skipped when the stack holds no card
  but stack[0], as in round 1</span></li>
<li><b>At the table:</b> each player writes their stack positions on a slip of paper, e.g. <code>2 2 4</code>
  for two locks on <code>stack[2]</code> and one on <code>stack[4]</code>. Everyone reveals at once and
  places the locks. <span class="c">// you need paper and a pencil; not yet tried on paper</span></li>
<li>Locks still reach the stack in the usual ways too: a loaded card's own lock and the <code>LOCK</code> card
  (and lock-and-load, if you use it).</li>
</ul>

<h2># strategy in three lines</h2>
<ul>
<li>Nothing in the stack is yours for good. A card you load is only yours if nobody piles more locks on it.</li>
<li>Watch registers: everyone's tiles are public, so a lit pip you need may be one a rival needs too.</li>
<li>Banking is never wasted: 1 to 3 VP now, and it denies a rival the data.</li>
</ul>

<h2 class="pb"># printing and making the kit</h2>
<p>This is the <b>{PAPER_NAME[paper]}</b> edition. Print at <b>100% / actual size</b> (not "fit to page").</p>
<ul>
<li><b>cards</b> (double-sided): print with "flip on long edge". Every front page is followed by its back.
  Print the first sheet (<code>duplex_test()</code>) on its own first to check alignment. If your printer cannot print
  double-sided, print the odd pages, put the stack back in the tray, then print the even pages; or print both and glue them back to back.</li>
<li><b>boards</b> (single-sided): five virus boards, the CPU board and the tracks sheet.</li>
<li><b>card stock</b>: 160-250 gsm card for cards, tiles and tokens. Or print on paper and slip the cards into sleeves in front of an old playing card.</li>
<li>Cut cards on the crop marks in the margins. Leave the 2 mm gaps between cards: they give the backs room to land.</li>
<li>Cards are 63 x 88 mm (standard poker size).</li>
</ul>
<p class="c">// Race Condition v1 print-and-play. Fonts: Monaspace Neon and Radon (SIL Open Font License 1.1).</p>
'''


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

CSS = """
*{box-sizing:border-box}
html,body{margin:0;background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{font-family:var(--mono);color:var(--fg);font-size:8pt;line-height:1.3}
.page{position:relative;width:var(--pw);height:var(--ph);overflow:hidden;break-after:page;page-break-after:always;background:#fff}
.page:last-child{break-after:auto;page-break-after:auto}
.plabel{position:absolute;left:0;right:0;bottom:1.2mm;text-align:center;font-size:6pt;color:var(--faint)}
.it{position:absolute}
.it>*{width:100%;height:100%}
.cm{position:absolute;border-left:.2mm solid #000;border-top:.2mm solid #000}
.c{font-family:var(--hand);color:var(--com)}
/* cards */
.card{position:relative;border:.35mm solid var(--line);border-radius:3mm;padding:3.2mm 3.4mm 3mm 4.6mm;display:flex;flex-direction:column;gap:1.6mm;overflow:hidden;background:#fff}
.card.ins::before,.card.prog::before,.card.aid::before{content:"";position:absolute;left:0;top:0;bottom:0;width:1.6mm;background:var(--tc,var(--accent));opacity:.85}
.card.prog{--tc:var(--kw)}.card.aid{--tc:var(--accent)}
.hd{display:flex;justify-content:space-between;align-items:baseline;gap:2mm}
.nm{font-size:15pt;font-weight:800;color:var(--tc,var(--fg));letter-spacing:-.02em}
.mp{display:flex;align-items:center;gap:.7mm;font-size:8pt;color:var(--num)}
.mp i{display:inline-block;width:1.7mm;height:1.7mm;border-radius:50%;border:.25mm solid var(--fg)}
.mp i.on{background:var(--fg)}
.mp b{margin-left:1mm}
.sig{font-weight:700;font-size:9.5pt;color:var(--fn)}
.when{font-size:7.5pt;margin-top:-1mm}
.tx{font-size:8pt;line-height:1.35}
.wm{flex:1;display:flex;align-items:center;justify-content:center;font-size:30pt;font-weight:800;color:#eef1f4;min-height:0}
.data{background:var(--panel);border:.25mm solid var(--line);border-radius:2mm;padding:1.6mm 2mm 1.2mm}
.dl{font-size:8pt;display:flex;gap:1.4mm;align-items:baseline;flex-wrap:wrap}
.v{color:var(--var);font-weight:700}.n{color:var(--num)}.f{color:var(--fn)}.k{color:var(--kw)}
.pips{display:flex;justify-content:space-between;margin-top:1.2mm;padding:0 1mm}
.pip{display:flex;flex-direction:column;align-items:center;gap:.4mm}
.pip i{width:7mm;height:7mm;border-radius:50%;border:.45mm solid var(--fg);background:#fff}
.pip.on i{background:var(--fg)}
.pip b{font-size:6.5pt;color:var(--muted);font-weight:400}
.ft{font-size:6pt;position:absolute;right:3mm;bottom:1.2mm}
.data+.ft{position:static;text-align:right;margin-top:-.8mm}
/* backs */
.back{border-color:var(--line);display:flex;align-items:center;justify-content:center}
.rain{position:absolute;inset:2mm;font-size:6.2pt;line-height:1.24;color:#e3e8ee;text-align:center;overflow:hidden;letter-spacing:.02em}
.mid{position:relative;text-align:center;background:#fff;padding:3mm 4mm;border:.35mm solid var(--line);border-radius:2mm}
.br{font-size:22pt;font-weight:800;color:var(--fn);line-height:1}
.pb .br{color:var(--kw)}.tb .br{color:var(--accent)}
.bt{font-size:10.5pt;font-weight:800;margin:1mm 0 .5mm}
/* program */
.bonus{font-size:11pt;font-weight:800;color:var(--tag)}
.pg{display:flex;flex-direction:column;gap:.6mm;margin:1mm 0}
.pg .row{display:grid;grid-template-columns:12mm 1fr 9mm;align-items:center;gap:1mm}
.pg .row>.n{font-weight:700;text-align:right}
.pg .w{display:flex;gap:1.2mm;justify-content:center}
.pg .lbls b{width:7mm;text-align:center;font-size:6.5pt;color:var(--muted);font-weight:400}
.tl{width:7mm;height:7mm;border:.35mm solid var(--line);border-radius:1.2mm;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:9pt;color:var(--faint)}
.tl.on{background:#ddf4ff;color:var(--str);border-color:var(--accent)}
.tl.fl{outline:.6mm solid var(--kw);outline-offset:.4mm}
.arrow{text-align:center;font-weight:800;color:var(--muted);font-size:9pt;line-height:1}
/* aid + title */
.aid dl{margin:0;display:grid;gap:.8mm}
.aid dt{font-weight:800;color:var(--fn);font-size:8pt}
.aid dd{margin:0 0 0 2mm;font-size:6.9pt;line-height:1.3}
.aid ol{margin:0;padding-left:4mm;display:grid;gap:1.1mm;font-size:6.9pt;line-height:1.3}
.aid .nm{font-size:11.5pt}
.hd2{font-weight:800;color:var(--fn);font-size:8pt;margin-top:.5mm}
.title{justify-content:center;text-align:center;gap:3mm}
.tt{font-size:13pt;font-weight:800;color:var(--fn)}
/* duplex test */
.tst{position:relative;border:.2mm dashed var(--line)}
.cross{position:absolute;left:50%;top:50%;width:0;height:0}
.cross i{position:absolute;background:#000}
.cross .h{left:-12mm;width:24mm;top:-.1mm;height:.2mm}.cross .v{top:-12mm;height:24mm;left:-.1mm;width:.2mm}
.cross .sq{position:absolute;border:.15mm solid var(--accent)}
.s1{left:-1mm;top:-1mm;width:2mm;height:2mm}.s2{left:-2mm;top:-2mm;width:4mm;height:4mm}.s3{left:-3mm;top:-3mm;width:6mm;height:6mm}
.tc{position:absolute;left:0;right:0;top:62%;text-align:center;font-size:10pt}
.testnote{position:absolute;left:4mm;right:4mm;top:4mm;font-size:6.6pt;line-height:1.3}
/* tokens */
.tk>div{border:.2mm solid var(--line);display:flex;align-items:center;justify-content:center;background:#fff}
.tile{font-size:20pt;font-weight:800;color:var(--faint);border-radius:1.5mm}
.tile.on{background:#eef7ff !important;color:var(--str);border:.5mm solid var(--accent) !important}
.tok{position:relative;border-radius:1mm}
.vpm{flex-direction:column;gap:0;border:.6mm solid var(--pc) !important;border-radius:2.5mm;color:var(--pc);line-height:1}
.vpm span{font-size:5pt;font-weight:700}.vpm b{font-size:13pt;font-weight:800}
.tok svg{display:block}
.pid{gap:1mm;border-radius:1mm;border-color:var(--pc) !important;color:var(--pc);font-weight:800;font-size:8pt}
.mk{font-weight:800;font-size:6.5pt;color:var(--fg);border-radius:50% !important;text-align:center}
.tlabel{position:absolute;font-size:7pt}
/* boards */
.halves{display:flex;flex-direction:column;gap:4mm;height:100%}
.cutline{border-top:.3mm dashed var(--faint);margin:0 -4mm}
.board{border:.4mm solid var(--line);border-radius:3mm;padding:4mm 5mm;display:flex;flex-direction:column;gap:3mm;border-top:2.2mm solid var(--pc);overflow:hidden}
.bh{display:flex;align-items:center;gap:2.5mm}
.bn{font-size:15pt;font-weight:800;color:var(--pc)}
.bh .c{font-size:7.5pt}
.bb{display:flex;gap:5mm;flex:1;min-height:0}
.col1{display:flex;flex-direction:column;gap:2mm;width:66mm;flex:none}
.col2{flex:1;display:flex;flex-direction:column;gap:2.5mm;min-width:0}
.slot{border:.4mm dashed var(--faint);border-radius:3mm;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1mm;text-align:center}
.cardslot{width:66mm;height:91mm;flex:none}
.done{font-size:7pt}
.reg .lb{font-size:7.5pt}
.rslots{display:flex;gap:3mm;margin:1.5mm 0}
.rs{display:flex;flex-direction:column;align-items:center;gap:.6mm}
.rs b{font-size:9pt;color:var(--muted)}
.rs .sq{width:20mm;height:20mm;border:.4mm solid var(--pc);border-radius:2mm}
.hext{display:grid;grid-template-columns:repeat(8,1fr);gap:.6mm;font-size:6pt;color:var(--muted)}
.hext span,.hexbig span{display:flex;gap:1mm;justify-content:center;border:.2mm solid var(--line);border-radius:1mm;padding:.3mm 0}
.hext b,.hexbig b{color:var(--num)}
.zone{border:.3mm solid var(--line);border-radius:2mm;padding:1.5mm 2mm;font-size:7pt;flex:1}
.zone.ready{flex:1.6}
.circ{display:flex;gap:2mm;margin-top:1.2mm}
.circ i{width:9mm;height:9mm;border-radius:50%;border:.3mm dashed var(--pc)}
.cpu ol{margin:1mm 0;padding-left:4.5mm;display:grid;gap:1.2mm;font-size:7.6pt}
/* tracks */
.tracks{display:flex;flex-direction:column;gap:2.5mm}
.tracks .lb{font-size:8pt;margin-top:2mm}
.score{display:grid;grid-template-columns:repeat(10,1fr);gap:1mm}
.sc{height:19mm;border:.3mm solid var(--line);border-radius:1.5mm;display:flex;flex-direction:column;align-items:center;justify-content:center}
.sc b{font-size:12pt}.sc span{font-size:6pt;color:var(--num)}
.sc.five{border-color:var(--accent);border-width:.5mm}
.two{display:grid;grid-template-columns:1.25fr 1fr;gap:6mm}
.rounds,.order{display:grid;grid-template-columns:repeat(6,1fr);gap:1mm}.order{grid-template-columns:repeat(5,1fr)}
.rd,.od{height:16mm;border:.3mm solid var(--line);border-radius:1.5mm;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.5mm}
.rd b,.od b{font-size:12pt}.rd .c,.od .c{font-size:6pt}
.tabs{display:grid;grid-template-columns:repeat(3,1fr);gap:2mm 3mm}
.tab{height:12mm;border:.3mm dashed var(--faint);display:flex;align-items:center;justify-content:space-between;padding:0 3mm;font-weight:700;font-size:9pt}
.tab .c{font-size:6pt;font-weight:400}
.hexbig{display:grid;grid-template-columns:repeat(8,1fr);gap:1mm;font-size:8pt;color:var(--muted)}
.hexbig span{padding:.8mm 0}
/* rulebook */
.rules{font-size:9pt;line-height:1.45}
.rules .cover{border-bottom:.4mm solid var(--line);padding-bottom:3mm;margin-bottom:2mm}
.rules .cover .tt{font-size:22pt}
.rules .meta{margin-top:2mm;font-size:8pt}
.rules h2{font-size:12pt;color:var(--fn);margin:5mm 0 1.5mm;break-after:avoid}
.rules h3{font-size:9.5pt;color:var(--fn);margin:3mm 0 1mm;break-after:avoid}
.rules p,.rules li{margin:0 0 1.6mm}
.rules ol,.rules ul{padding-left:6mm;margin:0 0 2mm}
.rules code{color:var(--var);font-weight:600}
.rules table{border-collapse:collapse;width:100%;font-size:8pt;margin:1mm 0 2mm;break-inside:auto}
.rules td,.rules th{border-bottom:.2mm solid var(--line);padding:1mm 1.5mm;vertical-align:top;text-align:left}
.rules tr{break-inside:avoid}
.rules .sig{color:var(--fn);font-weight:700}
.rules td.mono{white-space:nowrap}
.rules .box{border:.3mm solid var(--line);border-left:1.6mm solid var(--accent);border-radius:1.5mm;padding:2mm 3mm;margin:2mm 0;font-size:8.5pt;break-inside:avoid}
.rules .hexbig{margin:1mm 0 2mm}
.rules .pb{break-before:page}
"""


def document(paper: str, title: str, body: str, flow: bool = False) -> str:
    pw, ph = PAPER[paper]
    margin = "14mm 15mm 16mm" if flow else "0"
    footer = ""
    return f'''<!doctype html>
<html lang="en" data-skin="github-light"><head><meta charset="utf-8">
<title>{e(title)}</title>
<style>{theme_css()}</style>
<style>@page{{size:{pw}mm {ph}mm;margin:{margin}}}:root{{--pw:{pw}mm;--ph:{ph}mm}}{CSS}</style>
</head><body{' class="rules"' if flow else ''}>{body}{footer}</body></html>'''


def cards_document(paper: str) -> str:
    pages = duplex_test(paper)
    sheets = card_sheets(paper)
    for n, items in enumerate(sheets, 1):
        kind = "instruction cards" if any("ins" in i.front or "title" in i.front for i in items[:1]) else "program cards + player aids"
        pages += duplex_sheet(paper, items, f"sheet {n + 1}: {kind}")
    tok, labels = token_sheet(paper)
    m = ""
    pages.append(page(paper, labels + m + "".join(place(i, "front", paper) for i in tok), f"// sheet {len(sheets) + 2}: tokens · front"))
    pages.append(page(paper, "".join(place(i, "back", paper) for i in tok), f"// sheet {len(sheets) + 2}: tokens · back (print on the reverse)"))
    return document(paper, f"Race Condition - cards and tokens ({PAPER_NAME[paper]}, double-sided)", "".join(pages))


def boards_document(paper: str) -> str:
    return document(paper, f"Race Condition - boards ({PAPER_NAME[paper]})", "".join(boards_pages(paper)))


def rules_document(paper: str) -> str:
    return document(paper, f"Race Condition - rules ({PAPER_NAME[paper]})", rules_body(paper), flow=True)


DOCS = {"cards": cards_document, "boards": boards_document, "rules": rules_document}


def write_html(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for paper in PAPER:
        for name, make in DOCS.items():
            p = out / f"race-condition-{name}-{paper}.html"
            p.write_text(make(paper), encoding="utf-8")
            paths.append(p)
    return paths


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--html-dir", type=Path, default=WEB / "dist" / "pnp")
    ap.add_argument("--pdf-dir", type=Path, default=ROOT / "print")
    ap.add_argument("--html-only", action="store_true")
    a = ap.parse_args(argv)
    paths = write_html(a.html_dir)
    print(f"wrote {len(paths)} HTML files to {a.html_dir}")
    if a.html_only:
        return
    node = shutil.which("node")
    if not node:
        sys.exit("node not found: open the HTML files in a browser and print them (margins: none, background graphics: on)")
    a.pdf_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([node, str(WEB / "pnp_pdf.js"), str(a.pdf_dir), *map(str, paths)], check=True)


if __name__ == "__main__":
    main()
