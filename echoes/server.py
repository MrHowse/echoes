"""Online play server for Race Condition (standard library only).

  python -m echoes.server --port 8000
  python -m echoes.server --host 0.0.0.0 --port 8000 --password letmein --data games

How it works
- The server owns every game. It runs the Python rules engine and the Python bots.
- Each seat has a secret join link (/play/<token>). Whoever holds the link is that seat.
- A browser only ever receives its own seat's view: its own hand and program, everyone's
  public information, and counts for everything else. The seed and deck order never leave
  the server, so the client cannot reconstruct hidden cards.
- Moves are POSTed and checked against the legal moves; updates are pushed to every open
  page with Server-Sent Events, so live play and slow play (days) both work.
- Every game is saved as JSON (seed + move list) and replayed on restart.
- Turn notifications (echoes/notify.py): players who leave their contact details on their
  seat page get one email or ntfy push when a turn has waited a few minutes without them,
  and one reminder a day later.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import secrets
import threading
import time
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from .bots import BOTS, make_bot
from .config import GameConfig, race_condition
from .engine import Action, step, validate
from .notify import Notifier, NotifySettings, clean_contact
from .state import GameState, new_game
from .webtheme import inline_theme, theme_block

WEB = Path(__file__).resolve().parent.parent / "web"
SEAT_KINDS = ("human", "greedy", "mcfast", "mc", "random")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
MAX_BODY = 16_384
SAVE_VERSION = 2   # 2: the race preset deals from the 40 printed program cards


def make_config(preset: str, overrides: dict) -> GameConfig:
    fixed = {k: tuple(v) if isinstance(v, list) else v for k, v in overrides.items()}
    if preset == "race":
        return race_condition(**fixed)
    return replace(GameConfig(), **fixed)


class Game:
    """One game: authoritative state, its seats and its move history."""

    def __init__(self, gid: str, preset: str, overrides: dict, seed: int, seats: list[dict],
                 admin: str, created: float, store: Path | None, bot_delay: float, base: str = ""):
        self.id, self.preset, self.overrides, self.seed = gid, preset, overrides, seed
        self.base = base                       # address the game was created from, for links
        self.seats, self.admin, self.created = seats, admin, created
        self.store, self.bot_delay = store, bot_delay
        self.state: GameState = new_game(len(seats), make_config(preset, overrides), seed=seed)
        self.history: list[Action] = []
        self.version = 0
        self.cond = threading.Condition()
        self.bots = {i: make_bot(s["kind"]) for i, s in enumerate(seats) if s["kind"] != "human"}
        self.bot_rng = random.Random(seed * 7919 + 1)
        self._bot_thread: threading.Thread | None = None
        # notifications: whose turn since when, who has the page open, when they last did
        self.notifier: Notifier | None = None
        self.public_url: str | None = None
        self.turn: dict | None = dict(seat=self.state.current, since=created, sent=False, reminded=False)
        self.watchers = [0] * len(seats)
        self.last_seen = [0.0] * len(seats)
        self.last_test = [0.0] * len(seats)

    # ---- persistence ------------------------------------------------------
    def to_json(self) -> dict:
        return dict(version=SAVE_VERSION, id=self.id, preset=self.preset, overrides=self.overrides, seed=self.seed,
                    seats=self.seats, admin=self.admin, created=self.created, base=self.base,
                    turn=self.turn, history=[[a.kind, a.card, list(a.targets)] for a in self.history])

    def save(self) -> None:
        if self.store is None:
            return
        path = self.store / f"{self.id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_json()))
        os.replace(tmp, path)

    @classmethod
    def from_json(cls, d: dict, store: Path | None, bot_delay: float) -> Game:
        overrides = dict(d["overrides"])
        if d.get("version", 1) < 2 and d["preset"] == "race":
            overrides.setdefault("sheet_deck", "all")   # saved before the printed program deck: replay as dealt
        g = cls(d["id"], d["preset"], overrides, d["seed"], d["seats"], d["admin"],
                d["created"], store, bot_delay, d.get("base", ""))
        for kind, card, targets in d["history"]:
            a = Action(kind, card, tuple(targets))
            step(g.state, a)
            g.history.append(a)
        g.version = len(g.history)
        g.turn = d.get("turn") or (None if g.state.game_over else
                                   dict(seat=g.state.current, since=time.time(), sent=False, reminded=False))
        return g

    # ---- moves ------------------------------------------------------------
    def move(self, seat: int, kind: str, card, targets) -> str | None:
        """Apply a human move. Returns an error message, or None on success."""
        with self.cond:
            s = self.state
            if s.game_over:
                return "The game is over."
            if s.current != seat:
                return "It is not your turn."
            if self.seats[seat]["kind"] != "human":
                return "That seat is played by a bot."
            if kind not in ("play", "draw", "commit", "pass", "execute", "bank"):
                return "Unknown move."
            if card is not None and not isinstance(card, int):
                return "Bad card."
            if not isinstance(targets, list) or len(targets) > 4 or not all(isinstance(t, int) for t in targets):
                return "Bad targets."
            a = validate(s, kind, card, tuple(targets))
            if isinstance(a, str):
                return a
            self._apply(a)
            return None

    def _apply(self, a: Action) -> None:  # caller holds self.cond
        step(self.state, a)
        self.history.append(a)
        self.version += 1
        self._track_turn()
        self.save()
        self.cond.notify_all()
        self._ensure_bots()

    def _ensure_bots(self) -> None:  # caller holds self.cond
        s = self.state
        if s.game_over or self.seats[s.current]["kind"] == "human":
            return
        if self._bot_thread is None:
            self._bot_thread = threading.Thread(target=self._bot_loop, daemon=True)
            self._bot_thread.start()

    def _bot_loop(self) -> None:
        while True:
            with self.cond:
                s = self.state
                if s.game_over or self.seats[s.current]["kind"] == "human":
                    self._bot_thread = None
                    return
                seat, version = s.current, self.version
                view = s.determinize(seat, self.bot_rng)   # bots never see hidden cards
                quick = bool(s.decisions)
            time.sleep(min(self.bot_delay, 0.4) if quick else self.bot_delay)
            action = self.bots[seat].choose(view, seat, self.bot_rng)
            with self.cond:
                if self.version == version:
                    self._apply(action)

    # ---- notifications ------------------------------------------------------
    def _track_turn(self) -> None:  # caller holds self.cond
        s = self.state
        if s.game_over:
            if self.turn is not None:
                self.turn = None
                self._game_over_notice()
        elif self.turn is None or self.turn["seat"] != s.current:
            self.turn = dict(seat=s.current, since=time.time(), sent=False, reminded=False)

    def link(self, seat: int) -> str | None:
        base = (self.public_url or self.base or "").rstrip("/")
        return f"{base}/play/{self.seats[seat]['token']}" if base else None

    def _label(self, seat: int) -> str:
        return f"game {self.id} seat {chr(65 + seat)}"

    def _virus(self, seat: int) -> str:
        return ("Virus " if self.preset == "race" else "Player ") + chr(65 + seat)

    def _absent(self, seat: int, now: float, gap: float) -> bool:
        return self.watchers[seat] == 0 and now - self.last_seen[seat] >= gap

    def _send(self, seat: int, subject: str, text: str) -> list[str]:
        contact = self.seats[seat].get("notify") or {}
        if self.notifier is None or not contact:
            return []
        return self.notifier.send(contact, subject, text, self.link(seat), self._label(seat))

    def check_notify(self, now: float) -> None:
        """Called every few seconds: notify an absent player whose turn has been waiting."""
        if self.notifier is None:
            return
        cfg = self.notifier.settings
        with self.cond:
            t, s = self.turn, self.state
            if t is None or s.game_over or self.seats[t["seat"]]["kind"] != "human":
                return
            seat, waited = t["seat"], now - t["since"]
            if not self.seats[seat].get("notify") or not self._absent(seat, now, cfg.delay):
                return
            hours = waited / 3600
            what = "decide what to do with captured data" if s.decisions else "make your move"
            if cfg.remind and not t["reminded"] and waited >= cfg.remind:
                t["sent"] = t["reminded"] = True
                self._send(seat, f"Still your move in Race Condition (game {self.id})",
                           f"Reminder: it has been your turn for about {hours:.0f} hours. "
                           f"You are {self._virus(seat)}, round {s.round} of {s.config.rounds}. "
                           f"The others are waiting for you to {what}.")
                self.save()
            elif not t["sent"] and waited >= cfg.delay:
                t["sent"] = True
                self._send(seat, f"Your move in Race Condition (game {self.id})",
                           f"It is your turn: {what}. You are {self._virus(seat)}, "
                           f"round {s.round} of {s.config.rounds}.")
                self.save()

    def _game_over_notice(self) -> None:  # caller holds self.cond
        from .engine import winners
        if self.notifier is None:
            return
        w = winners(self.state)
        name = lambda i: f"{self._virus(i)} ({self.seats[i]['name'] or self.seats[i]['kind']})"
        result = (f"{name(w[0])} wins" if len(w) == 1 else "Shared win: " + " and ".join(map(name, w)))
        scores = ", ".join(f"{chr(65 + i)} {p.vp} VP" for i, p in enumerate(self.state.players))
        now = time.time()
        for i, seat in enumerate(self.seats):
            if seat["kind"] == "human" and self._absent(i, now, 0):
                self._send(i, f"Game over in Race Condition (game {self.id})", f"{result}. Final scores: {scores}.")

    def set_contact(self, seat: int, email, topic) -> str | None:
        if self.notifier is None:
            return "Notifications are off on this server."
        got = clean_contact(email, topic, self.notifier.settings)
        if isinstance(got, str):
            return got
        with self.cond:
            if got:
                self.seats[seat]["notify"] = got
            else:
                self.seats[seat].pop("notify", None)
            self.save()
        return None

    def send_test(self, seat: int) -> tuple[list[str], str | None]:
        now = time.time()
        with self.cond:
            if now - self.last_test[seat] < 60:
                return [], "Wait a minute between test messages."
            if not self.seats[seat].get("notify"):
                return [], "Save an email address or ntfy topic first."
            self.last_test[seat] = now
            used = self._send(seat, f"Test from Race Condition (game {self.id})",
                              f"Notifications for {self._virus(seat)} work. You will hear from the server when "
                              f"it is your turn and you have not had the game open for a few minutes.")
        return used, None

    def watch(self, seat: int, on: bool) -> None:
        with self.cond:
            self.watchers[seat] += 1 if on else -1
            self.last_seen[seat] = time.time()

    # ---- what one seat may see --------------------------------------------
    def view(self, seat: int) -> dict:
        with self.cond:
            s = self.state
            log = list(s.log)
            if log and log[0].startswith("New game"):
                log[0] = f"New game: {s.num_players} players"          # never reveal the seed

            def sheet(i):
                sh = s.sheets[i] if i < len(s.sheets) else None
                if sh is None:
                    return None
                if i == seat:
                    return dict(inp=sh.inp, out=sh.out, bonus=sh.bonus)
                return dict(hidden=True)

            state = dict(
                players=[dict(hand=list(p.hand) if i == seat else [-1] * len(p.hand), supply=p.supply,
                              reserve=p.reserve, vp=p.vp, programs=p.programs)
                         for i, p in enumerate(s.players)],
                deck=[-1] * len(s.deck), discard=list(s.discard),
                slots=[[dict(card=tc.card, owner=tc.owner, cubes=list(tc.cubes)) for tc in slot]
                       for slot in s.slots],
                pending=[dict(seat=p.seat, card=p.card, kind=p.kind, targets=list(p.targets))
                         for p in s.pending],
                round=s.round, turnInRound=s.turn_in_round, startSeat=s.start_seat,
                order=list(s.order), tokens=list(s.tokens), passed=list(s.passed),
                gameOver=s.game_over, ending=s.ending, log=log, lastEvents=[],
                stats=dict(echoes=s.stats.echoes, stolen=s.stats.stolen, fizzled=s.stats.fizzled,
                           sheets=s.stats.sheets, active=s.stats.active_captures, actions={}),
                data=list(s.data), registers=list(s.registers),
                sheets=[sheet(i) for i in range(s.num_players)], sheetDeck=[],
                decisions=[[d[0], d[1]] for d in s.decisions],
            )
            notify = None
            if self.notifier is not None:     # this seat's own contact details only
                notify = dict(self.notifier.settings.public(), **(self.seats[seat].get("notify") or {}))
            return dict(gameId=self.id, version=self.version, seat=seat, n=s.num_players,
                        preset=self.preset, overrides=self.overrides, notify=notify,
                        seats=[dict(kind=x["kind"], name=x["name"]) for x in self.seats], state=state)


class Lobby:
    """All games on this server, found by their secret tokens."""

    def __init__(self, store: Path | None, bot_delay: float = 1.2, notifier: Notifier | None = None,
                 public_url: str | None = None, tick: float | None = 15.0):
        self.store, self.bot_delay = store, bot_delay
        self.notifier, self.public_url = notifier, public_url
        self.games: dict[str, Game] = {}
        self.tokens: dict[str, tuple[Game, int | None]] = {}   # None = the creator's admin link
        self.lock = threading.Lock()
        if store is not None:
            store.mkdir(parents=True, exist_ok=True)
            for f in sorted(store.glob("*.json")):
                try:
                    self._index(Game.from_json(json.loads(f.read_text()), store, bot_delay))
                except Exception as e:  # a broken file should not stop the server
                    print(f"skipping {f.name}: {e}")
            for g in self.games.values():
                with g.cond:
                    g._ensure_bots()
        if notifier is not None and tick:
            threading.Thread(target=self._tick_loop, args=(tick,), daemon=True).start()

    def _tick_loop(self, every: float) -> None:
        while True:
            time.sleep(every)
            self.tick(time.time())

    def tick(self, now: float) -> None:
        for g in list(self.games.values()):
            try:
                g.check_notify(now)
            except Exception as e:   # one bad game must not stop the others
                print(f"notify check failed for game {g.id}: {e}")

    def _index(self, g: Game) -> None:
        g.notifier, g.public_url = self.notifier, self.public_url
        self.games[g.id] = g
        self.tokens[g.admin] = (g, None)
        for i, s in enumerate(g.seats):
            self.tokens[s["token"]] = (g, i)

    def create(self, preset: str, seats: list[tuple[str, str]], overrides: dict | None = None,
               seed: int | None = None, base: str = "") -> Game:
        if preset not in ("race", "classic"):
            raise ValueError("unknown game")
        if not 2 <= len(seats) <= 5:
            raise ValueError("choose 2 to 5 seats")
        for kind, _ in seats:
            if kind not in SEAT_KINDS or (kind != "human" and kind not in BOTS):
                raise ValueError(f"unknown seat type {kind!r}")
        rows = [dict(kind=k, name=(n or "").strip()[:24] or ("Player" if k == "human" else ""),
                     token=secrets.token_urlsafe(18)) for k, n in seats]
        g = Game(secrets.token_hex(4), preset, overrides or {},
                 seed if seed is not None else secrets.randbelow(2**31 - 1) + 1,
                 rows, secrets.token_urlsafe(18), time.time(), self.store, self.bot_delay, base)
        with self.lock:
            self._index(g)
        with g.cond:
            g.save()
            g._ensure_bots()
        return g

    def find(self, token: str) -> tuple[Game, int | None] | None:
        if not TOKEN_RE.match(token or ""):
            return None
        return self.tokens.get(token)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

PAGE_CSS = """<style>
*{box-sizing:border-box;min-width:0}body{margin:0;font-size:15px;line-height:1.55}
.wrap{max-width:860px;margin:0 auto;padding:24px max(4vw,16px)}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 16px;border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:16px}
h1{font-size:clamp(22px,4vw,32px);line-height:1.15;margin:0;font-weight:800}h1 .k{font-weight:500}
.sub{margin:4px 0 0;font-size:14px}.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:16px;margin-bottom:16px}
label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--var)}
select,input{font:14px var(--mono);background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;min-height:40px;padding:0 10px}
select:focus-visible,input:focus-visible,.btn:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.btn{font:700 15px var(--mono);min-height:44px;padding:0 18px;border-radius:6px;border:1px solid var(--btn);background:var(--btn);color:var(--btn-fg);cursor:pointer}
.link{display:grid;grid-template-columns:6em minmax(0,1fr);gap:4px 12px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}
.link code{font-size:13px;overflow-wrap:anywhere;color:var(--str)}.link b{color:var(--var);font-weight:500}
.err{color:var(--bad)}a{color:var(--accent)}.note{color:var(--muted);font-size:13px}
</style>"""


def top(title: str, sub: str = "") -> str:
    """Page heading in the board's style, with the theme picker."""
    return (f'<div class="top"><div><h1>{title}</h1>{f"<p class=sub>{sub}</p>" if sub else ""}</div>'
            '<label style="flex-direction:row;align-items:center;gap:6px">theme:<select data-skin-picker></select></label></div>')


SEAT_LABEL = {"human": "human", "greedy": "greedy bot (quick)", "mcfast": "Monte Carlo bot",
              "mc": "Monte Carlo bot (strong, slow)", "random": "random bot", "": "empty"}


def page(title: str, body: str) -> bytes:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>'
            f'{theme_block()}{PAGE_CSS}</head><body><div class="wrap">{body}</div></body></html>').encode()


def new_game_form(error: str = "", need_password: bool = False) -> bytes:
    defaults = ["human", "human", "greedy", ""]
    seats = "".join(
        f'<div><label style="color:var(--{chr(65 + i)})">seat {chr(65 + i)}<select name="seat{i}">'
        + "".join(f'<option value="{k}"{" selected" if k == (defaults + [""])[i] else ""}>{v}</option>'
                  for k, v in SEAT_LABEL.items())
        + f'</select></label><label style="margin-top:6px">name<input name="name{i}" maxlength="24" '
          f'placeholder="optional"></label></div>' for i in range(5))
    pw = ('<label style="margin-top:12px">password <span class="c">// set by whoever runs the server</span><input name="password" type="password" '
          'required></label>') if need_password else ""
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    return page("New online game", f"""
{top('<span class="k">new</span> Game<span class="dim">()</span>', '<span class="c">// Race Condition online: create a game, then send each player their own secret link</span>')}
<form class="panel" method="post" action="/new">
  <label style="margin-bottom:12px">game<select name="preset"><option value="race">Race Condition</option>
  <option value="classic">Contested Echoes (classic)</option></select></label>
  <div class="grid">{seats}</div>{pw}{err}
  <p class="c">// bots are played by the server, so a game with bots keeps moving even when nobody has it open</p>
  <button class="btn" type="submit">create_game()</button>
</form>""")


def admin_page(g: Game, base: str) -> bytes:
    rows = "".join(
        f'<div class="link"><b style="color:var(--{chr(65 + i)})">seat {chr(65 + i)}</b><span>{html.escape(s["name"]) or SEAT_LABEL.get(s["kind"], s["kind"])} '
        + (f'<span class="c">// human</span>' if s["kind"] == "human" else "") + '</span>'
        + (f'<span></span><code>{html.escape(base)}/play/{s["token"]}</code>' if s["kind"] == "human" else "")
        + "</div>" for i, s in enumerate(g.seats))
    st = g.state
    status = "game over" if st.game_over else f"round {st.round}, waiting for seat {chr(65 + st.current)}"
    note = (f'<span class="c">// {status}. Keep this page\'s address private: '
            'it is the only place these links are listed.</span>')
    return page("Game links", f"""
{top(f'game <span class="n">{g.id}</span>', note)}
<div class="panel"><p class="c" style="margin-top:0">// send each human player their own link, privately: anyone with a link plays that seat</p>{rows}</div>""")


class Handler(BaseHTTPRequestHandler):
    lobby: Lobby
    password: str | None = None
    public_url: str | None = None
    server_version = "RaceCondition/1"
    ping = 20.0          # seconds between keep-alives; a closed tab is noticed at the next one

    def log_message(self, fmt, *args):  # quieter log, no tokens
        path = re.sub(r"/(play|api|game)/[A-Za-z0-9_-]+", r"/\1/<token>", self.path)
        print(f"{self.address_string()} {self.command} {path} -> {args[1] if len(args) > 1 else ''}")

    def base_url(self) -> str:
        if self.public_url:
            return self.public_url.rstrip("/")
        proto = self.headers.get("X-Forwarded-Proto", "http")
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "localhost"
        return f"{proto}://{host}"

    def send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")       # links carry secret tokens
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, code: int, obj) -> None:
        self.send(code, json.dumps(obj).encode(), "application/json")

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request too large")
        return self.rfile.read(n)

    # ---- GET ----
    def do_GET(self):
        parts = [p for p in self.path.split("?")[0].split("/") if p]
        if not parts:
            return self.send(200, new_game_form(need_password=bool(self.password)))
        if parts == ["healthz"]:
            return self.send(200, b"ok", "text/plain")
        if len(parts) == 2 and parts[0] == "play":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.send(404, page("Not found", "<h1>Link not found</h1><p>Check the link you were sent.</p>"))
            return self.send(200, board_html(parts[1]))
        if len(parts) == 2 and parts[0] == "game":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is not None:
                return self.send(404, page("Not found", "<h1>Link not found</h1>"))
            return self.send(200, admin_page(hit[0], self.base_url()))
        if len(parts) == 3 and parts[0] == "api":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.json(404, {"error": "unknown link"})
            game, seat = hit
            if parts[2] == "state":
                return self.json(200, game.view(seat))
            if parts[2] == "events":
                return self.events(game, seat)
        self.send(404, page("Not found", "<h1>Not found</h1>"))

    def events(self, game: Game, seat: int) -> None:
        """Server-Sent Events: push this seat's view whenever the game changes."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        last = -1
        game.watch(seat, True)
        try:
            while True:
                with game.cond:
                    if game.version == last:
                        game.cond.wait(timeout=self.ping)
                    changed = game.version != last
                if changed:
                    v = game.view(seat)
                    last = v["version"]
                    self.wfile.write(b"data: " + json.dumps(v).encode() + b"\n\n")
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        finally:
            game.watch(seat, False)

    # ---- POST ----
    def do_POST(self):
        parts = [p for p in self.path.split("?")[0].split("/") if p]
        try:
            raw = self.body()
        except ValueError:
            return self.json(413, {"error": "request too large"})
        if parts == ["new"]:
            form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}
            if self.password and not secrets.compare_digest(form.get("password", ""), self.password):
                return self.send(403, new_game_form("Wrong password.", True))
            seats = [(form.get(f"seat{i}", ""), form.get(f"name{i}", "")) for i in range(5)]
            seats = [s for s in seats if s[0]]
            try:
                g = self.lobby.create(form.get("preset", "race"), seats, base=self.base_url())
            except ValueError as e:
                return self.send(400, new_game_form(str(e), bool(self.password)))
            return self.send(303, b"", extra={"Location": f"/game/{g.admin}"})
        if len(parts) == 3 and parts[0] == "api" and parts[2] in ("notify", "notify-test"):
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.json(404, {"error": "unknown link"})
            game, seat = hit
            if parts[2] == "notify-test":
                used, err = game.send_test(seat)
                return self.json(409, {"error": err}) if err else self.json(200, {"sent": used})
            try:
                req = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                return self.json(400, {"error": "bad request"})
            if not isinstance(req, dict):
                return self.json(400, {"error": "bad request"})
            err = game.set_contact(seat, req.get("email"), req.get("ntfy"))
            return self.json(409, {"error": err}) if err else self.json(200, game.view(seat))
        if len(parts) == 3 and parts[0] == "api" and parts[2] == "action":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.json(404, {"error": "unknown link"})
            game, seat = hit
            try:
                req = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                return self.json(400, {"error": "bad request"})
            if not isinstance(req, dict):
                return self.json(400, {"error": "bad request"})
            err = game.move(seat, req.get("kind"), req.get("card"), req.get("targets", []))
            if err:
                return self.json(409, {"error": err})
            return self.json(200, game.view(seat))
        self.json(404, {"error": "not found"})


def board_html(token: str) -> bytes:
    """The browser board, with this seat's token baked in (read fresh, so edits show on reload)."""
    app = (WEB / "app.html").read_text()
    engine = (WEB / "engine.js").read_text()
    online = json.dumps({"token": token})
    doc = inline_theme(app).replace("/*__ENGINE__*/", engine).replace("/*__ONLINE__*/null", online)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"></head><body>' + doc + "</body></html>").encode()


def serve(host: str, port: int, store: Path | None, password: str | None, public_url: str | None,
          bot_delay: float, notify: NotifySettings | None = None) -> ThreadingHTTPServer:
    notify = notify or NotifySettings()
    tick = min(15.0, max(1.0, notify.delay / 4))     # check often enough for short delays
    Handler.lobby = Lobby(store, bot_delay, Notifier(notify), public_url, tick)
    Handler.ping = min(20.0, max(1.0, notify.delay / 4))
    Handler.password = password
    Handler.public_url = public_url
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Race Condition online server")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to accept connections from other machines")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    ap.add_argument("--data", default="games", help="folder for saved games ('' = keep in memory only)")
    ap.add_argument("--password", default=os.environ.get("RACE_PASSWORD"),
                    help="required to create games (or set RACE_PASSWORD)")
    ap.add_argument("--public-url", default=os.environ.get("RACE_PUBLIC_URL"),
                    help="address players use, e.g. https://race.example.com (for the links shown)")
    ap.add_argument("--bot-delay", type=float, default=1.2, help="seconds a bot waits before moving")
    env = os.environ.get
    n = ap.add_argument_group("turn notifications")
    n.add_argument("--notify-delay", type=float, default=3, help="minutes into a turn before an absent player is notified")
    n.add_argument("--remind-after", type=float, default=24, help="hours into a turn for one reminder (0 = none)")
    n.add_argument("--ntfy-server", default=env("RACE_NTFY_SERVER", "https://ntfy.sh"), help="'' turns ntfy off")
    n.add_argument("--smtp-host", default=env("RACE_SMTP_HOST"), help="mail server; email is off without it")
    n.add_argument("--smtp-port", type=int, default=int(env("RACE_SMTP_PORT", 587)))
    n.add_argument("--smtp-security", choices=("starttls", "ssl", "none"), default=env("RACE_SMTP_SECURITY", "starttls"))
    n.add_argument("--smtp-user", default=env("RACE_SMTP_USER"))
    n.add_argument("--smtp-from", default=env("RACE_SMTP_FROM"), help="sender address, e.g. Race Condition <games@example.com>")
    args = ap.parse_args(argv)
    notify = NotifySettings(delay=args.notify_delay * 60, remind=args.remind_after * 3600,
                            smtp_host=args.smtp_host, smtp_port=args.smtp_port, smtp_security=args.smtp_security,
                            smtp_user=args.smtp_user, smtp_password=env("RACE_SMTP_PASSWORD"),
                            smtp_from=args.smtp_from, ntfy_server=args.ntfy_server or None)
    httpd = serve(args.host, args.port, Path(args.data) if args.data else None, args.password,
                  args.public_url, args.bot_delay, notify)
    print(f"Race Condition server on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    print(f"notifications: email {'on' if notify.email_ok else 'off'}, ntfy {'on (' + notify.ntfy_server + ')' if notify.ntfy_ok else 'off'}, "
          f"after {args.notify_delay:g} min, reminder after {args.remind_after:g} h")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
