"""HTML for the online server's own pages (the board itself is web/app.html).

Every function returns a complete page as bytes. Anything a person typed (names, survey
comments) is escaped here, so callers pass raw values.
"""

from __future__ import annotations

import html
import time
from urllib.parse import quote

from .config import KNOWN_MODULES
from .webtheme import theme_block

# Optional rules offered when setting up a game (expansion modules that are ready to play).
GAME_OPTIONS = ("lock-and-load", "secret-locks")

e = html.escape

PAGE_CSS = """<style>
*{box-sizing:border-box;min-width:0}body{margin:0;font-size:15px;line-height:1.55}
.wrap{max-width:900px;margin:0 auto;padding:24px max(4vw,16px)}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 16px;border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:12px}
h1{font-size:clamp(22px,4vw,32px);line-height:1.15;margin:0;font-weight:800}h1 .k{font-weight:500}
h2{font-size:18px;margin:22px 0 8px}
.sub{margin:4px 0 0;font-size:14px}.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:16px;margin-bottom:16px}
label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--var)}
select,input,textarea{font:14px var(--mono);background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;min-height:40px;padding:0 10px}
textarea{padding:8px 10px;min-height:80px}
select:focus-visible,input:focus-visible,textarea:focus-visible,.btn:focus-visible,a:focus-visible,.lnk:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stack{display:grid;gap:12px;max-width:420px}
.btn{font:700 15px var(--mono);min-height:44px;padding:0 18px;border-radius:6px;border:1px solid var(--btn);background:var(--btn);color:var(--btn-fg);cursor:pointer}
.btn.small{min-height:34px;font-size:13px;padding:0 10px;background:var(--card);color:var(--fg);border-color:var(--line)}
.link{display:grid;grid-template-columns:6em minmax(0,1fr);gap:4px 12px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}
.link code,.code{font-size:13px;overflow-wrap:anywhere;color:var(--str)}
.url{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}.url a{font-size:13px;overflow-wrap:anywhere}.link b{color:var(--var);font-weight:500}
.mods{border:1px solid var(--line);border-radius:6px;margin:14px 0 0;padding:8px 12px 10px}.mods legend{font-size:13px;color:var(--var);padding:0 4px}
label.chk{flex-direction:row;align-items:flex-start;gap:10px;padding:6px 0;font-size:14px;color:var(--fg)}label.chk input{min-height:0;width:20px;height:20px;margin:2px 0 0;flex:none}label.chk b{white-space:nowrap}
.err{color:var(--bad)}.ok{color:var(--ok)}a{color:var(--accent)}.note{color:var(--muted);font-size:13px}
.nav{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;font-size:14px;margin:0 0 18px}
.nav form{display:inline}.lnk{background:none;border:0;padding:0;font:inherit;color:var(--accent);text-decoration:underline;cursor:pointer;min-height:0}
.tbl{width:100%;overflow-x:auto;margin-bottom:12px}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500}td.r,th.r{text-align:right}
.games{display:grid;gap:8px}
.gm{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 12px;padding:10px 12px;border:1px solid var(--line);border-radius:6px;background:var(--card)}
.gm.turn{border-color:var(--accent);box-shadow:inset 3px 0 0 var(--accent)}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px;margin-bottom:12px}
.kv div{border:1px solid var(--line);border-radius:6px;padding:8px 10px;background:var(--card)}
.kv b{display:block;font-size:20px;color:var(--num)}.kv span{font-size:12.5px;color:var(--muted)}
blockquote{margin:6px 0 12px;padding:6px 12px;border-left:3px solid var(--line);color:var(--fg)}
</style>"""

SEAT_LABEL = {"human": "human", "greedy": "greedy bot (quick)", "mcfast": "Monte Carlo bot",
              "mc": "Monte Carlo bot (strong, slow)", "random": "random bot", "": "empty"}


def when(t: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "-"


def top(title: str, sub: str = "") -> str:
    """Page heading in the board's style, with the theme picker. `title`/`sub` are markup."""
    return (f'<div class="top"><div><h1>{title}</h1>{f"<p class=sub>{sub}</p>" if sub else ""}</div>'
            '<label style="flex-direction:row;align-items:center;gap:6px">theme:<select data-skin-picker></select></label></div>')


RULES_LINK = '<a href="/rules/v2">v2 rules</a><a href="/rules">v1 rules</a>'

# Copy buttons (data-copy): the clipboard needs HTTPS or localhost, so fall back to selecting the link.
COPY_JS = """<script>document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-copy]"); if (!b) return;
  const done = (t) => { b.textContent = t; setTimeout(() => { b.textContent = "copy()"; }, 1600); };
  const pick = () => { const a = b.parentElement.querySelector("a"); const r = document.createRange();
    r.selectNodeContents(a); const s = getSelection(); s.removeAllRanges(); s.addRange(r); done("press Ctrl+C"); };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(b.dataset.copy).then(() => done("copied"), pick);
  else pick();
});</script>"""


def url_box(url: str) -> str:
    """A link to open plus a button that copies it (seat links, invite and reset links)."""
    return (f'<span class="url"><a href="{e(url)}" target="_blank" rel="noopener noreferrer">{e(url)}</a>'
            f'<button class="btn small" type="button" data-copy="{e(url)}">copy()</button></span>')


def nav(user: dict | None) -> str:
    if not user:
        return f'<nav class="nav"><a href="/">home</a>{RULES_LINK}<a href="/login">sign_in()</a></nav>'
    items = ['<a href="/">home</a>', RULES_LINK, '<a href="/me">my_stats</a>', '<a href="/leaderboard">leaderboard</a>']
    if user["admin"]:
        items += ['<a href="/stats">design_stats</a>', '<a href="/admin">admin</a>']
    items.append('<form method="post" action="/logout"><button class="lnk" type="submit">sign_out()</button></form>')
    return (f'<nav class="nav"><span class="c">// signed in as</span> <b class="v">{e(user["name"])}</b>'
            + "".join(items) + "</nav>")


def page(title: str, body: str, user: dict | None = None, with_nav: bool = True) -> bytes:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{e(title)}</title>'
            f'{theme_block()}{PAGE_CSS}</head><body><div class="wrap">'
            f'{nav(user) if with_nav else f"<nav class=nav>{RULES_LINK}</nav>"}{body}{COPY_JS}'
            f'</div></body></html>').encode()


def message(title: str, text: str, user: dict | None = None, code_title: str | None = None) -> bytes:
    return page(title, top(code_title or e(title)) + f'<div class="panel"><p style="margin:0">{text}</p></div>', user)


def err(msg: str) -> str:
    return f'<p class="err" role="alert">{e(msg)}</p>' if msg else ""


# ---- games ---------------------------------------------------------------------

def new_game_form(error: str = "", need_password: bool = False, user: dict | None = None,
                  values: dict | None = None) -> str:
    """The new-game panel (markup), used on the home page."""
    v = values or {}
    defaults = ["human", "human", "greedy", "", ""]
    seats = "".join(
        f'<div><label style="color:var(--{chr(65 + i)})">seat {chr(65 + i)}<select name="seat{i}">'
        + "".join(f'<option value="{k}"{" selected" if k == v.get(f"seat{i}", defaults[i]) else ""}>{lab}</option>'
                  for k, lab in SEAT_LABEL.items())
        + f'</select></label><label style="margin-top:6px">name<input name="name{i}" maxlength="24" '
          f'value="{e(v.get(f"name{i}", "@" + user["name"] if user and i == 0 else ""))}" '
          f'placeholder="{"@username or name" if user else "optional"}"></label></div>' for i in range(5))
    pw = ('<label style="margin-top:12px">password <span class="c">// set by whoever runs the server, or sign in</span>'
          '<input name="password" type="password" required autocomplete="current-password"></label>') if need_password else ""
    hint = ('<p class="c">// type @username to put the game on that player\'s list and count it in their stats; '
            'a plain name makes a guest seat</p>') if user else ""
    mods = ('<fieldset class="mods"><legend>optional rules <span class="c">// Race Condition v1 only, '
            'see the rules page</span></legend>'
            + "".join(f'<label class="chk"><input type="checkbox" name="mod_{m}"{" checked" if v.get("mod_" + m) else ""}>'
                      f'<span><b>{m}</b><br><span class="c">// {e(KNOWN_MODULES[m].split(": ", 1)[-1])}</span></span></label>'
                      for m in GAME_OPTIONS) + "</fieldset>")
    return f"""<form class="panel" method="post" action="/new">
  <label style="margin-bottom:12px">game<select name="preset">
  <option value="race2">Race Condition v2 · Code stack</option>
  <option value="race"{" selected" if v.get("preset") == "race" else ""}>Race Condition v1 · Locks</option>
  <option value="classic"{" selected" if v.get("preset") == "classic" else ""}>Contested Echoes (classic)</option></select></label>
  <p class="note" id="stackInfo">Send data to your neighbour. Push code onto the stack to repair your input or divert theirs.
  <a href="/rules/v2" target="_blank" rel="noopener">How to play v2</a></p>
  <p><button type="button" class="btn small" id="soloSeats">Set up solo vs 3 bots</button></p>
  <div class="grid">{seats}</div>{mods}{hint}{pw}{err(error)}
  <p class="c">// bots are played by the server, so a game with bots keeps moving even when nobody has it open</p>
  <button class="btn" type="submit">create_game()</button>
</form><script>
const preset = document.querySelector('select[name="preset"]');
function showPreset() {{
  const mods = preset.form.querySelector('.mods');
  mods.hidden = mods.disabled = preset.value !== 'race';
  document.getElementById('stackInfo').hidden = preset.value !== 'race2';
}}
preset.addEventListener('change', showPreset);
document.getElementById('soloSeats').addEventListener('click', () => {{
  ['human', 'greedy', 'greedy', 'greedy', ''].forEach((kind, i) => {{
    preset.form.elements['seat' + i].value = kind;
    if (i) preset.form.elements['name' + i].value = '';
  }});
}});
showPreset();
</script>"""


def home(user: dict | None, games: list[dict], form: str, setup_needed: bool) -> bytes:
    """`games`: this user's games, already summarised (see server.my_games)."""
    parts = [top('race_condition<span class="dim">()</span> <span class="k">online</span>',
                 '<span class="c">// create a game, then send each player their own secret link</span>')]
    if setup_needed:
        parts.append('<div class="panel"><b>No accounts yet.</b> <a href="/setup">Create the first (admin) account</a> '
                     'with the server password.</div>')
    if user:
        parts.append('<h2># my_games</h2>')
        if games:
            rows = []
            for g in games:
                cls = "gm turn" if g["your_turn"] else "gm"
                links = " ".join(f'<a href="/play/{e(t)}">play seat {s}</a>' for s, t in g["seats"])
                if g["admin"]:
                    links += f' <a href="/game/{e(g["admin"])}">links</a>'
                rows.append(f'<div class="{cls}"><span><b class="n">{e(g["id"])}</b> · {e(g["rules"])} · {e(g["players"])}</span>'
                            f'<span class="{"v" if g["your_turn"] else "c"}">{e(g["status"])}</span><span>{links}</span></div>')
            parts.append('<div class="games">' + "".join(rows) + "</div>")
        else:
            parts.append('<p class="c">// no games yet: create one below, or ask a friend to seat you with @'
                         f'{e(user["name"])}</p>')
    parts.append("<h2># new_game</h2>" + form)
    return page("Race Condition online", "".join(parts), user)


def game_links(g, base: str, user: dict | None) -> bytes:
    rows = "".join(
        f'<div class="link"><b style="color:var(--{chr(65 + i)})">seat {chr(65 + i)}</b><span>{e(s["name"]) or SEAT_LABEL.get(s["kind"], s["kind"])} '
        + ('<span class="c">// human</span>' if s["kind"] == "human" else "") + '</span>'
        + ('<span></span>' + url_box(base + "/play/" + s["token"]) if s["kind"] == "human" else "")
        + "</div>" for i, s in enumerate(g.seats))
    st = g.state
    status = "game over" if st.game_over else f"round {st.round}, waiting for seat {chr(65 + st.current)}"
    note = (f'<span class="c">// {e(g.rules)} · {status}. Keep this page\'s address private: '
            'it is the only place these links are listed.</span>')
    return page("Game links", f"""
{top(f'game <span class="n">{e(g.id)}</span>', note)}
<div class="panel"><p class="c" style="margin-top:0">// send each human player their own link, privately: anyone with a link plays that seat</p>{rows}</div>""", user)


def stack_rules(user: dict | None) -> bytes:
    return page("Race Condition v2", top("Race Condition v2 · Code stack") + """
<section class="panel">
<p>Turn your public four-bit register into the output on your secret program. A one-bit program scores
4 VP and a two-bit program scores 8 VP. Score it, reveal it and start the next one at its input.</p>
<h2>One round</h2>
<p>Everyone starts with five cards. The leader plays first in each pass. A rotating start seat breaks ties.
Your address always stays the same.</p>
<ol>
<li><b>Load.</b> Send one card's value to the next seat in letter order. The last seat sends to A.
Keep a useful card for the patch pass.</li>
<li><b>Patch.</b> Spend a second card. Use its value as an XOR mask, its printed instruction, or NOP.
The preview shows what would happen if the stack ran now. Anyone still to play can change the result.</li>
<li><b>Run.</b> The last patch goes first. Each instruction reads whatever is in memory
when it runs. The CPU delivers the final value at your address to you.</li>
<li><b>Decide.</b> Apply the value to flip each lit bit in your register, or discard the value
and keep your register. Then everyone draws back to five.</li>
</ol>
<h2>Instructions</h2>
<p><code>XOR [C], 0x2</code> flips the 2 bit at C. Bits are worth 8, 4, 2, 1 from left to right.</p>
<p><code>XCHG [A], [C]</code> swaps your own input at A with C's input.</p>
<p><code>MOV [A], [C]</code> copies C into A. Pick any destination first, then a different source.
The source keeps its value. <code>NOP</code> spends the card and changes nothing.</p>
<h2>A repair in three lines</h2>
<p>You are A and need 0x4 to turn 0x3 into 0x7. B has queued an exchange with A, then C queued an
exchange with B. C holds 0x6. Push <code>XOR [C], 0x2</code>. It runs first, turning C's 0x6 into 0x4.
The exchanges take that 0x4 through B to you.</p>
<p>After six rounds, most VP wins. If tied, more completed programs wins. Then compare the rounds
when you finished your last programs. Earlier wins. If still tied, work backwards through previous
programs. Identical records share the win.
The board counts a delivery as rerouted if it came from another address, including by copy.</p>
<a href="/rules">Read the original v1 rules</a></section>""", user)


# ---- accounts ----------------------------------------------------------------------

def _pw_fields(confirm: bool = True, new: bool = True) -> str:
    ac = "new-password" if new else "current-password"
    out = f'<label>password<input name="password" type="password" required minlength="8" autocomplete="{ac}"></label>'
    if confirm:
        out += f'<label>password, again<input name="password2" type="password" required minlength="8" autocomplete="{ac}"></label>'
    return out


def login(error: str = "", next_url: str = "/", name: str = "") -> bytes:
    return page("Sign in", top('sign_in<span class="dim">()</span>', '<span class="c">// accounts are by invite: ask the person who runs this server</span>')
                + f"""<form class="panel stack" method="post" action="/login">
<input type="hidden" name="next" value="{e(next_url)}">
<label>username<input name="name" required autocomplete="username" value="{e(name)}"></label>
{_pw_fields(confirm=False, new=False)}{err(error)}<button class="btn" type="submit">sign_in()</button></form>
<p class="c">// forgot your password? the server's admin can send you a reset link</p>""")


def signup(kind: str, token: str, error: str = "", name: str = "") -> bytes:
    """kind: 'setup' (first admin), 'join' (invite) or 'reset'."""
    title = {"setup": "first admin account", "join": "create your account", "reset": "choose a new password"}[kind]
    action = "/setup" if kind == "setup" else f"/{kind}/{quote(token)}"
    fields = ""
    if kind == "setup":
        fields += ('<label>server password <span class="c">// RACE_PASSWORD on the server</span>'
                   '<input name="server_password" type="password" required></label>')
    if kind != "reset":
        fields += (f'<label>username <span class="c">// 3-20 letters, digits, - or _</span><input name="name" required '
                   f'pattern="[A-Za-z0-9_-]{{3,20}}" autocomplete="username" value="{e(name)}"></label>')
    return page(title, top(e(title)) + f"""<form class="panel stack" method="post" action="{action}">
{fields}{_pw_fields()}{err(error)}<button class="btn" type="submit">save()</button></form>""", with_nav=False)


def admin(user: dict, users: list[dict], invites: list[dict], new_link: str = "", new_link_kind: str = "",
          error: str = "") -> bytes:
    made = ""
    if new_link:
        what = "Invite link (works once, for 7 days)" if new_link_kind == "invite" else "Password reset link (works once, for 48 hours)"
        made = (f'<div class="panel"><b class="ok">{what}:</b><p style="margin:6px 0 0">{url_box(new_link)}</p>'
                '<p class="c" style="margin:6px 0 0">// send it privately; it is shown only now</p></div>')
    urows = "".join(
        f'<tr><td><b>{e(u["name"])}</b>{" <span class=c>// admin</span>" if u["admin"] else ""}</td>'
        f'<td>{when(u["created"])}</td><td>{"switched off" if u["disabled"] else "active"}</td><td>'
        f'<form method="post" action="/admin/reset" style="display:inline"><input type="hidden" name="uid" value="{u["id"]}">'
        f'<button class="btn small" type="submit">reset_link()</button></form> '
        + ("" if u["id"] == user["id"] else
           f'<form method="post" action="/admin/disable" style="display:inline"><input type="hidden" name="uid" value="{u["id"]}">'
           f'<input type="hidden" name="off" value="{0 if u["disabled"] else 1}">'
           f'<button class="btn small" type="submit">{"switch_on()" if u["disabled"] else "switch_off()"}</button></form>')
        + "</td></tr>" for u in users)
    irows = "".join(
        f'<tr><td>{when(i["created"])}</td><td>{when(i["expires"])}</td><td>{e(i["made_by"] or "")}</td><td>'
        f'<form method="post" action="/admin/revoke"><input type="hidden" name="ref" value="{e(i["ref"])}">'
        f'<button class="btn small" type="submit">revoke()</button></form></td></tr>' for i in invites)
    body = top('admin<span class="dim">()</span>', '<span class="c">// invite people, reset passwords, switch accounts off</span>') + err(error) + made
    body += ('<form method="post" action="/admin/invite" class="panel"><button class="btn" type="submit">new_invite()</button>'
             ' <span class="c">// one link per person</span></form>')
    body += f'<h2># accounts</h2><div class="tbl"><table><tr><th>user</th><th>since</th><th>status</th><th></th></tr>{urows}</table></div>'
    if invites:
        body += f'<h2># open_invites</h2><div class="tbl"><table><tr><th>made</th><th>expires</th><th>by</th><th></th></tr>{irows}</table></div>'
    body += ('<h2># data</h2><p><a href="/stats">design_stats</a> · <a href="/export/games.json">games.json</a> '
             '<span class="c">// finished games with every move, replayable</span> · <a href="/export/seats.csv">seats.csv</a> '
             '<span class="c">// one row per player per game</span> · <a href="/export/surveys.csv">surveys.csv</a></p>')
    return page("Admin", body, user)


# ---- stats -------------------------------------------------------------------------

def _table(cols: list[tuple[str, str]], rows: list[dict], right: set[str] = frozenset()) -> str:
    head = "".join(f'<th class="{"r" if k in right else ""}">{e(label)}</th>' for k, label in cols)
    body = "".join("<tr>" + "".join(f'<td class="{"r" if k in right else ""}">{e("-" if r.get(k) is None else str(r[k]))}</td>'
                                   for k, _ in cols) + "</tr>" for r in rows)
    return f'<div class="tbl"><table><tr>{head}</tr>{body}</table></div>'


def _kv(items: list[tuple[str, object]]) -> str:
    return '<div class="kv">' + "".join(f'<div><b>{e("-" if v is None else str(v))}</b><span>{e(k)}</span></div>'
                                        for k, v in items) + "</div>"


def leaderboard(user: dict, rows: list[dict]) -> bytes:
    cols = [("user", "player"), ("games", "games"), ("wins", "wins"), ("win_pct", "win %"), ("avg_vp", "avg VP"),
            ("programs", "programs/game"), ("hijacks", "hijacks/game"), ("vs_humans", "games with 2+ humans")]
    body = top('leaderboard<span class="dim">()</span>', '<span class="c">// finished games where the seat was signed in; a shared win counts as a win</span>')
    body += _table(cols, rows, {"games", "wins", "win_pct", "avg_vp", "programs", "hijacks", "vs_humans"}) if rows \
        else '<p class="c">// no finished games with signed-in players yet</p>'
    return page("Leaderboard", body, user)


def me(user: dict, totals: dict | None, games: list[dict]) -> bytes:
    body = top(f'stats<span class="dim">(</span><span class="v">{e(user["name"])}</span><span class="dim">)</span>')
    if not totals:
        return page("My stats", body + '<p class="c">// no finished games on your account yet. Games count when your '
                    'seat is @' + e(user["name"]) + ', or when you claim the seat on its page.</p>', user)
    body += _kv([("games", totals["games"]), ("wins", totals["wins"]), ("win %", totals["win_pct"]),
                 ("average VP", totals["avg_vp"]), ("programs per game", totals["programs"]),
                 ("hijacks per game", totals["hijacks"])])
    rows = [dict(g, when=when(g["finished"]), result=("shared win" if g["shared"] else "win") if g["win"] else f"place {g['place']}",
                 opponents=", ".join(g["opponents"])) for g in games]
    body += "<h2># games</h2>" + _table([("when", "finished"), ("game", "game"), ("seat", "seat"), ("result", "result"),
                                          ("vp", "VP"), ("programs", "programs"), ("hijacks", "hijacks"),
                                          ("opponents", "opponents"), ("rules", "rules")], rows, {"vp", "programs", "hijacks"})
    return page("My stats", body, user)


def design(user: dict, d: dict, versions: list[str]) -> bytes:
    opts = '<option value="">all</option>' + "".join(
        f'<option value="{e(v)}"{" selected" if v == d["rules"] else ""}>{e(v)}</option>' for v in versions)
    body = top('design_stats<span class="dim">()</span>',
               '<span class="c">// Race Condition games finished on this server. Small samples: treat as hints, not verdicts.</span>')
    body += (f'<form method="get" action="/stats" class="nav"><label style="flex-direction:row;align-items:center;gap:6px">'
             f'rules version<select name="rules">{opts}</select></label><button class="btn small" type="submit">filter()</button>'
             f'<span class="c">// export everything from <a href="/admin">admin</a></span></form>')
    by_n = ", ".join(f"{n} players: {c}" for n, c in d["by_n"].items()) or "none"
    body += _kv([("finished games", d["games"]), ("by player count", by_n)])
    if d["games"]:
        s = d["summary"]
        body += "<h2># games</h2>" + _kv([
            ("winner's VP (mean)", s["winning_vp"]), ("winning margin (mean)", s["margin"]),
            ("top two level on VP", f'{s["level_on_vp_pct"]}%'), ("shared wins", f'{s["shared_win_pct"]}%'),
            ("programs per player", s["programs_per_player"]), ("data hijacked", f'{s["hijack_pct"]}%'),
            ("data lost to ties", f'{s["lost_pct"]}%'), ("turns per game", s["turns"]),
            ("minutes per game (median)", s["median_minutes"])])
        rows = [dict(n=n, games=v["games"], fair=f'{v["fair"]}%',
                     **{chr(65 + i): f"{p}%" for i, p in enumerate(v["pct"])}) for n, v in d["seat_wins"].items()]
        cols = [("n", "players"), ("games", "games")] + [(chr(65 + i), f"seat {chr(65 + i)}") for i in range(5)] + [("fair", "fair share")]
        body += "<h2># seat_balance</h2><p class=c>// share of wins by seat; a shared win is split</p>" + _table(cols, rows)
        body += "<h2># humans_and_bots</h2>" + _table(
            [("kind", "seat type"), ("seats", "seats"), ("win_pct", "win %"), ("avg_vp", "avg VP"),
             ("programs", "programs"), ("hijacks", "hijacks")], d["kinds"], {"seats", "win_pct", "avg_vp", "programs", "hijacks"})
        if d["actions"]:
            body += "<h2># v1_turns</h2>" + _table(
                [("who", "who"), ("loads", "load %"), ("fetches", "fetch %"), ("placements", "place locks %")], d["actions"],
                {"loads", "fetches", "placements"})
        if d["patches"]:
            body += "<h2># v2_patches</h2><p class=c>// rerouted data includes copies from other addresses</p>" + _table(
                [("who", "who"), ("xor", "XOR %"), ("xchg", "XCHG %"), ("mov", "MOV %"), ("nop", "NOP %")],
                d["patches"], {"xor", "xchg", "mov", "nop"})
        body += "<h2># cards</h2>" + _table([("card", "card"), ("per_game", "loaded per game"), ("hijack_pct", "data hijacked %")],
                                            d["cards"], {"per_game", "hijack_pct"})
    sv = d["survey"]
    body += "<h2># playtest_survey</h2>"
    if sv["answers"]:
        dist = lambda m, keys: ", ".join(f"{k}: {m.get(k, 0)}" for k in keys)  # noqa: E731
        body += _kv([("answers", sv["answers"]), ("fun (1-5)", sv["fun"]), ("clarity (1-5)", sv["clarity"]),
                     ("length", dist(sv["length"], ("short", "right", "long"))),
                     ("play again", dist(sv["again"], ("yes", "maybe", "no")))])
        for c in sv["comments"]:
            who = c["user"] or f'seat {c["seat"]}'
            body += (f'<p class="c" style="margin:10px 0 0">// game {e(c["game"])}, {e(who)}, rules {e(c["rules"] or "?")}</p>'
                     + (f'<blockquote><b>confusing:</b> {e(c["confusing"])}</blockquote>' if c["confusing"] else "")
                     + (f'<blockquote>{e(c["comments"])}</blockquote>' if c["comments"] else ""))
    else:
        body += '<p class="c">// no survey answers yet: players see the survey when a game ends</p>'
    return page("Design stats", body, user)
