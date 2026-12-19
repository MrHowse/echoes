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
import json
import os
import random
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import replace
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from . import pages, stats
from .accounts import Accounts, clean_survey
from .bots import BOTS, make_bot
from .config import RULES_VERSION, STACK_VERSION, GameConfig, edition, race_condition, race_v2
from .engine import Action, step, validate
from .notify import Notifier, NotifySettings, clean_contact
from .state import GameState, new_game
from .webtheme import inline_board

SEAT_KINDS = ("human", "greedy", "mcfast", "mc", "random")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
MAX_BODY = 16_384
SAVE_VERSION = 2   # 2: the race preset deals from the 40 printed program cards
COOKIE = "rc_session"
ROOT = Path(__file__).resolve().parent.parent


def build_id() -> str:
    """The code version this server runs (git commit), shown on pages and stored with each game."""
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def rules_for(preset: str, save_version: int = SAVE_VERSION, modules: tuple[str, ...] = ()) -> str:
    """The edition a game is played under: rules version plus expansion modules ("1.1+events")."""
    if preset == "race2":
        return STACK_VERSION
    if preset != "race":
        return edition("classic", modules)
    return edition("1.0" if save_version < 2 else RULES_VERSION, modules)


def make_config(preset: str, overrides: dict) -> GameConfig:
    fixed = {k: tuple(v) if isinstance(v, list) else v for k, v in overrides.items()}
    if preset == "race2":
        return race_v2(**fixed)
    if preset == "race":
        return race_condition(**fixed)
    return replace(GameConfig(), **fixed)


class Game:
    """One game: authoritative state, its seats and its move history."""

    def __init__(self, gid: str, preset: str, overrides: dict, seed: int, seats: list[dict],
                 admin: str, created: float, store: Path | None, bot_delay: float, base: str = "",
                 rules: str | None = None, build: str = "", creator: int | None = None):
        self.id, self.preset, self.overrides, self.seed = gid, preset, overrides, seed
        self.base = base                       # address the game was created from, for links
        config = make_config(preset, overrides)
        # Edition (rules version + modules), so stats can be split by it.
        self.rules = rules or rules_for(preset, modules=config.modules)
        self.build, self.creator = build, creator # code version at creation; account that made it
        self.finished: float | None = None
        self.seats, self.admin, self.created = seats, admin, created
        self.store, self.bot_delay = store, bot_delay
        self.state: GameState = new_game(len(seats), config, seed=seed)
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
        return dict(version=SAVE_VERSION, revision=self.version, id=self.id, preset=self.preset,
                    overrides=self.overrides, seed=self.seed,
                    seats=self.seats, admin=self.admin, created=self.created, base=self.base,
                    rules=self.rules, build=self.build, creator=self.creator, finished=self.finished,
                    turn=self.turn, history=[[a.kind, a.card, list(a.targets)] + ([list(a.extra)] if a.extra else []) for a in self.history])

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
                d["created"], store, bot_delay, d.get("base", ""),
                d.get("rules") or rules_for(d["preset"], d.get("version", 1)), d.get("build", ""), d.get("creator"))
        for kind, card, targets, *extra in d["history"]:      # extra: a lock-and-load bonus lock
            a = Action(kind, card, tuple(targets), tuple(extra[0]) if extra else ())
            step(g.state, a)
            g.history.append(a)
        g.version = d.get("revision", len(g.history))  # claiming a seat also advances the board
        g.finished = d.get("finished")
        g.turn = d.get("turn") or (None if g.state.game_over else
                                   dict(seat=g.state.current, since=time.time(), sent=False, reminded=False))
        return g

    # ---- moves ------------------------------------------------------------
    def move(self, seat: int, kind: str, card, targets, extra=(), version=None) -> str | None:
        """Apply a human move. Returns an error message, or None on success."""
        with self.cond:
            s = self.state
            if s.game_over:
                return "The game is over."
            if version is not None and version != self.version:
                return "The board changed. Check the latest move and try again."
            if s.current != seat:
                return "It is not your turn."
            if self.seats[seat]["kind"] != "human":
                return "That seat is played by a bot."
            kinds = (("load", "xor", "mov", "xchg", "nop", "execute", "discard") if self.preset == "race2"
                     else ("play", "draw", "commit", "pass", "execute", "bank", "bid"))
            if kind not in kinds:
                return "Unknown move."
            if card is not None and type(card) is not int:
                return "Bad card."
            if not isinstance(targets, list) or len(targets) > 4 or not all(type(t) is int for t in targets):
                return "Bad targets."
            if not isinstance(extra, (list, tuple)) or len(extra) > 1 or not all(isinstance(t, int) for t in extra):
                return "Bad bonus lock."
            a = validate(s, kind, card, tuple(targets), tuple(extra))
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
            if self.finished is None:
                self.finished = time.time()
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
        return ("Virus " if self.state.config.payload else "Player ") + chr(65 + seat)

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

    def claim(self, seat: int, uid: int, name: str) -> str | None:
        """Put a guest seat on an account (for its player's game list and stats)."""
        with self.cond:
            s = self.seats[seat]
            if s["kind"] != "human":
                return "Only human seats can be claimed."
            if s.get("user"):
                return None if s["user"] == uid else "This seat already belongs to another account."
            s["user"] = uid
            if not s.get("name") or s["name"] == "Player":
                s["name"] = name
            self.version += 1          # every open page refreshes its names
            self.save()
            self.cond.notify_all()
        return None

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

            # Secret locks (module): other players' locks placed this round stay hidden until
            # everyone has placed; they are taken off the board and back into supply in this view.
            hidden = [(i, c) for i, c in s.bids if i != seat]
            back = [sum(1 for i, _ in hidden if i == k) for k in range(s.num_players)]

            def cubes(tc):
                out = list(tc.cubes)
                for i, c in hidden:
                    if c == tc.card:
                        out[i] -= 1
                return out

            state = dict(
                players=[dict(hand=list(p.hand) if i == seat else [-1] * len(p.hand), supply=p.supply + back[i],
                              reserve=p.reserve, vp=p.vp, programs=p.programs, programRounds=list(p.program_rounds))
                         for i, p in enumerate(s.players)],
                deck=[-1] * len(s.deck), discard=list(s.discard),
                slots=[[dict(card=tc.card, owner=tc.owner, cubes=cubes(tc)) for tc in slot]
                       for slot in s.slots],
                pending=[dict(seat=p.seat, card=p.card, kind=p.kind, targets=list(p.targets))
                         for p in s.pending],
                round=s.round, turnInRound=s.turn_in_round, startSeat=s.start_seat,
                order=list(s.order), tokens=list(s.tokens), passed=list(s.passed),
                gameOver=s.game_over, ending=s.ending, log=log, lastEvents=[],
                stats=dict(echoes=s.stats.echoes, stolen=s.stats.stolen, fizzled=s.stats.fizzled,
                           sheets=s.stats.sheets, active=s.stats.active_captures, actions={}),
                data=list(s.data), registers=list(s.registers),
                memory=list(s.memory),
                sheets=[sheet(i) for i in range(s.num_players)], sheetDeck=[],
                decisions=[[d[0], d[1]] for d in s.decisions],
                bidding=list(s.bidding), bids=[[i, c] for i, c in s.bids if i == seat],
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
                 public_url: str | None = None, tick: float | None = 15.0, accounts: Accounts | None = None):
        self.store, self.bot_delay = store, bot_delay
        self.notifier, self.public_url = notifier, public_url
        if store is not None:
            store.mkdir(parents=True, exist_ok=True)
        self.accounts = accounts or Accounts(store / "race.db" if store is not None else None)
        self.build = build_id()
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

    def create(self, preset: str, seats: list[tuple], overrides: dict | None = None,
               seed: int | None = None, base: str = "", creator: int | None = None) -> Game:
        """`seats`: (kind, name) or (kind, name, account id) per seat."""
        if preset not in ("race", "race2", "classic"):
            raise ValueError("unknown game")
        if not 2 <= len(seats) <= 5:
            raise ValueError("choose 2 to 5 seats")
        for kind, *_ in seats:
            if kind not in SEAT_KINDS or (kind != "human" and kind not in BOTS):
                raise ValueError(f"unknown seat type {kind!r}")
        rows = []
        for k, n, *uid in seats:
            row = dict(kind=k, name=(n or "").strip()[:24] or ("Player" if k == "human" else ""),
                       token=secrets.token_urlsafe(18))
            if uid and uid[0] and k == "human":
                row["user"] = uid[0]
            rows.append(row)
        g = Game(secrets.token_hex(4), preset, overrides or {},
                 seed if seed is not None else secrets.randbelow(2**31 - 1) + 1,
                 rows, secrets.token_urlsafe(18), time.time(), self.store, self.bot_delay, base,
                 build=self.build, creator=creator)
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

SEAT_LABEL = pages.SEAT_LABEL


def new_game_form(error: str = "", need_password: bool = False) -> bytes:
    """The signed-out home page with the new-game form (kept for older callers)."""
    return pages.home(None, [], pages.new_game_form(error, need_password), False)


def seat_name(g: Game, i: int) -> str:
    s = g.seats[i]
    return s["name"] or SEAT_LABEL.get(s["kind"], s["kind"])


def my_games(lobby: Lobby, uid: int) -> list[dict]:
    """Games with a seat on this account, or that it created: its turn first, then running, then finished."""
    from .engine import winners
    out = []
    for g in list(lobby.games.values()):
        seats = [(chr(65 + i), s["token"]) for i, s in enumerate(g.seats) if s.get("user") == uid]
        if not seats and g.creator != uid:
            continue
        with g.cond:
            st = g.state
            players = ", ".join(f"{chr(65 + i)} {seat_name(g, i)}" for i in range(len(g.seats)))
            if st.game_over:
                w = winners(st)
                status = "finished: " + (" and ".join(seat_name(g, i) for i in w) + (" share the win" if len(w) > 1 else " wins"))
                your_turn, rank = False, 2
            else:
                cur = st.current
                your_turn = g.seats[cur].get("user") == uid and g.seats[cur]["kind"] == "human"
                status = "your turn" if your_turn else f"round {st.round}: waiting for {seat_name(g, cur)}"
                rank = 0 if your_turn else 1
        out.append(dict(id=g.id, players=players, rules=g.rules, status=status, your_turn=your_turn, seats=seats,
                        admin=g.admin if g.creator == uid else None, rank=rank, t=g.finished or g.created))
    out.sort(key=lambda x: (x["rank"], -x["t"]))
    running = [x for x in out if x["rank"] < 2]
    return running + [x for x in out if x["rank"] == 2][:20]


class Handler(BaseHTTPRequestHandler):
    lobby: Lobby
    password: str | None = None
    public_url: str | None = None
    server_version = "RaceCondition/1"
    ping = 20.0          # seconds between keep-alives; a closed tab is noticed at the next one

    def log_message(self, fmt, *args):  # quieter log, no tokens
        path = re.sub(r"/(play|api|game|join|reset)/[A-Za-z0-9_-]+", r"/\1/<token>", self.path)
        print(f"{self.address_string()} {self.command} {path} -> {args[1] if len(args) > 1 else ''}")

    @property
    def accounts(self) -> Accounts:
        return self.lobby.accounts

    def host_url(self) -> str:
        proto = self.headers.get("X-Forwarded-Proto", "http")
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "localhost"
        return f"{proto}://{host}"

    def base_url(self) -> str:
        return self.public_url.rstrip("/") if self.public_url else self.host_url()

    def send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra: dict | None = None,
             cookie: str | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # Links carry secret seat tokens, so never send them to other sites. ("no-referrer" would
        # also make browsers send "Origin: null" on this site's own form posts, failing same_origin.)
        self.send_header("Referrer-Policy", "same-origin")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, code: int, obj) -> None:
        self.send(code, json.dumps(obj).encode(), "application/json")

    def redirect(self, where: str, cookie: str | None = None) -> None:
        self.send(303, b"", extra={"Location": where}, cookie=cookie)

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("request too large")
        return self.rfile.read(n)

    # ---- who is asking ----
    def session_token(self) -> str | None:
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return c[COOKIE].value if COOKIE in c else None

    def user(self) -> dict | None:
        if not hasattr(self, "_user"):
            tok = self.session_token()
            self._user = self.accounts.session_user(tok) if tok else None
        return self._user

    def session_cookie(self, token: str | None) -> str:
        secure = "; Secure" if self.base_url().startswith("https://") else ""
        if token is None:
            return f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{secure}"
        return f"{COOKIE}={token}; Path=/; Max-Age={30 * 86400}; HttpOnly; SameSite=Lax{secure}"

    def same_origin(self) -> bool:
        """Refuse posts made by other sites. Browsers say where a POST came from: Sec-Fetch-Site in
        current ones, Origin in older ones. Scripts and tests send neither and are let through."""
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None:
            return site in ("same-origin", "none")
        origin = self.headers.get("Origin")
        return origin is None or origin in (self.base_url(), self.host_url())

    def need(self, admin: bool = False) -> dict | None:
        u = self.user()
        if u is None:
            self.redirect("/login?next=" + quote(urlsplit(self.path).path))
            return None
        if admin and not u["admin"]:
            self.send(403, pages.message("Not allowed", "This page is for admins.", u))
            return None
        return u

    def seat_view(self, game: Game, seat: int, user: dict | None) -> dict:
        v = game.view(seat)
        owner = game.seats[seat].get("user")
        owner_name = (self.accounts.user(owner) or {}).get("name") if owner else None
        v["account"] = dict(seatUser=owner_name, you=user["name"] if user else None,
                            canClaim=bool(user and not owner and game.seats[seat]["kind"] == "human"),
                            signIn="/login?next=" + quote(f"/play/{game.seats[seat]['token']}"))
        v["survey"] = dict(answers=self.accounts.survey(game.id, seat)) if v["state"]["gameOver"] else None
        return v

    def home(self, error: str = "", values: dict | None = None, code: int = 200) -> None:
        u = self.user()
        form = pages.new_game_form(error, bool(self.password) and not u, u, values)
        games = my_games(self.lobby, u["id"]) if u else []
        self.send(code, pages.home(u, games, form, self.accounts.user_count() == 0 and bool(self.password)))

    # ---- GET ----
    def do_GET(self):
        url = urlsplit(self.path)
        parts = [p for p in url.path.split("/") if p]
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not parts:
            return self.home()
        if parts == ["rules"]:
            return self.send(200, rules_html())
        if parts == ["rules", "v2"]:
            return self.send(200, pages.stack_rules(self.user()))
        if parts == ["healthz"]:
            return self.send(200, f"ok {self.lobby.build}".encode(), "text/plain")
        if parts == ["login"]:
            return self.redirect("/") if self.user() else self.send(200, pages.login(next_url=query.get("next", "/")))
        if parts == ["setup"]:
            if self.accounts.user_count():
                return self.send(404, pages.message("Already set up", "This server already has accounts. "
                                                    '<a href="/login">Sign in</a>.', self.user()))
            if not self.password:
                return self.send(409, pages.message("Set a server password first", "Start the server with RACE_PASSWORD "
                                                    "set; the first account is created with it."))
            return self.send(200, pages.signup("setup", ""))
        if len(parts) == 2 and parts[0] in ("join", "reset"):
            kind = "invite" if parts[0] == "join" else "reset"
            if not self.accounts.link(kind, parts[1]):
                return self.send(404, pages.message("Link expired", "This link has expired or has already been used. "
                                                    "Ask the server's admin for a new one."))
            return self.send(200, pages.signup(parts[0], parts[1]))
        if parts == ["admin"]:
            u = self.need(admin=True)
            return u and self.send(200, pages.admin(u, self.accounts.users(), self.accounts.open_invites()))
        if parts in (["me"], ["leaderboard"], ["stats"]) or (len(parts) == 2 and parts[0] == "export"):
            return self.stats_page(parts, query)
        if len(parts) == 2 and parts[0] == "play":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.send(404, pages.message("Not found", "Link not found. Check the link you were sent."))
            return self.send(200, board_html(parts[1]))
        if len(parts) == 2 and parts[0] == "game":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is not None:
                return self.send(404, pages.message("Not found", "Link not found."))
            return self.send(200, pages.game_links(hit[0], self.base_url(), self.user()))
        if len(parts) == 3 and parts[0] == "api":
            hit = self.lobby.find(parts[1])
            if not hit or hit[1] is None:
                return self.json(404, {"error": "unknown link"})
            game, seat = hit
            if parts[2] == "state":
                return self.json(200, self.seat_view(game, seat, self.user()))
            if parts[2] == "events":
                return self.events(game, seat)
        self.send(404, pages.message("Not found", "Nothing here.", self.user()))

    def stats_page(self, parts: list[str], query: dict) -> None:
        admin_only = parts[0] in ("stats", "export")
        u = self.need(admin=admin_only)
        if u is None:
            return
        games = list(self.lobby.games.values())
        recs = stats.records(games, self.accounts.names())
        if parts == ["me"]:
            mine = [r for r in stats.leaderboard(recs) if r["user"] == u["name"]]
            return self.send(200, pages.me(u, mine[0] if mine else None, stats.history(recs, u["id"])))
        if parts == ["leaderboard"]:
            return self.send(200, pages.leaderboard(u, stats.leaderboard(recs)))
        if parts == ["stats"]:
            rules = query.get("rules") or None
            d = stats.design(recs, self.accounts.surveys(), rules)
            return self.send(200, pages.design(u, d, stats.rules_versions(recs)))
        files = {
            "games.json": lambda: (json.dumps(stats.games_json(games, recs), indent=1), "application/json"),
            "seats.csv": lambda: (stats.seats_csv(recs), "text/csv; charset=utf-8"),
            "surveys.csv": lambda: (stats.surveys_csv(self.accounts.surveys()), "text/csv; charset=utf-8"),
        }
        if parts[1] not in files:
            return self.send(404, pages.message("Not found", "No such export.", u))
        text, ctype = files[parts[1]]()
        self.send(200, text.encode(), ctype,
                  extra={"Content-Disposition": f'attachment; filename="race-condition-{parts[1]}"'})

    def events(self, game: Game, seat: int) -> None:
        """Server-Sent Events: push this seat's view whenever the game changes."""
        user = self.user()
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
                    v = self.seat_view(game, seat, user)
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
        parts = [p for p in urlsplit(self.path).path.split("/") if p]
        try:
            raw = self.body()
        except ValueError:
            return self.json(413, {"error": "request too large"})
        if not self.same_origin():
            return self.send(403, pages.message("Not allowed", "That form came from another site."))
        form = lambda: {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}  # noqa: E731
        if parts == ["new"]:
            return self.new_game(form())
        if parts == ["login"]:
            f = form()
            got = self.accounts.login(f.get("name"), f.get("password"))
            if isinstance(got, str):
                return self.send(403, pages.login(got, f.get("next", "/"), f.get("name", "")))
            return self.redirect(safe_next(f.get("next")), self.session_cookie(self.accounts.new_session(got["id"])))
        if parts == ["logout"]:
            self.accounts.end_session(self.session_token())
            return self.redirect("/", self.session_cookie(None))
        if parts == ["setup"]:
            return self.first_admin(form())
        if len(parts) == 2 and parts[0] in ("join", "reset"):
            return self.join_or_reset(parts[0], parts[1], form())
        if len(parts) == 2 and parts[0] == "admin":
            return self.admin_action(parts[1], form())
        if len(parts) == 3 and parts[0] == "api":
            return self.api_post(parts[1], parts[2], raw)
        self.json(404, {"error": "not found"})

    def new_game(self, f: dict) -> None:
        u = self.user()
        if not u and self.password and not secrets.compare_digest(f.get("password", ""), self.password):
            return self.home("Wrong password (or sign in).", f, 403)
        seats = []
        for i in range(5):
            kind, name = f.get(f"seat{i}", ""), f.get(f"name{i}", "").strip()
            if not kind:
                continue
            uid = None
            if name.startswith("@") and kind == "human":
                acct = self.accounts.by_name(name[1:])
                if not acct or acct["disabled"]:
                    return self.home(f"No account called {name}.", f, 400)
                uid, name = acct["id"], acct["name"]
            seats.append((kind, name, uid))
        try:
            preset = f.get("preset", "race")
            mods = [m for m in pages.GAME_OPTIONS if f.get("mod_" + m)] if preset == "race" else []
            g = self.lobby.create(preset, seats, {"modules": mods} if mods else None,
                                  base=self.base_url(), creator=u["id"] if u else None)
        except ValueError as e:
            return self.home(str(e), f, 400)
        self.redirect(f"/game/{g.admin}")

    def first_admin(self, f: dict) -> None:
        if self.accounts.user_count() or not self.password:
            return self.send(404, pages.message("Already set up", "This server already has accounts."))
        if not secrets.compare_digest(f.get("server_password", ""), self.password):
            return self.send(403, pages.signup("setup", "", "Wrong server password.", f.get("name", "")))
        if f.get("password") != f.get("password2"):
            return self.send(400, pages.signup("setup", "", "The two passwords differ.", f.get("name", "")))
        got = self.accounts.create_user(f.get("name"), f.get("password"), admin=True)
        if isinstance(got, str):
            return self.send(400, pages.signup("setup", "", got, f.get("name", "")))
        self.redirect("/", self.session_cookie(self.accounts.new_session(got)))

    def join_or_reset(self, kind: str, token: str, f: dict) -> None:
        if f.get("password") != f.get("password2"):
            return self.send(400, pages.signup(kind, token, "The two passwords differ.", f.get("name", "")))
        if kind == "join":
            got = self.accounts.accept_invite(token, f.get("name"), f.get("password"))
        else:
            got = self.accounts.use_reset(token, f.get("password"))
        if isinstance(got, str):
            return self.send(400, pages.signup(kind, token, got, f.get("name", "")))
        self.redirect("/", self.session_cookie(self.accounts.new_session(got)))

    def admin_action(self, what: str, f: dict) -> None:
        u = self.need(admin=True)
        if u is None:
            return
        link, kind, error = "", "", ""
        if what == "invite":
            link, kind = f"{self.base_url()}/join/{self.accounts.make_link('invite', u['id'])}", "invite"
        elif what in ("reset", "disable"):
            try:
                target = self.accounts.user(int(f.get("uid", "")))
            except ValueError:
                target = None
            if target is None:
                error = "No such account."
            elif what == "reset":
                link, kind = f"{self.base_url()}/reset/{self.accounts.make_link('reset', u['id'], target['id'])}", "reset"
            elif target["id"] == u["id"]:
                error = "You cannot switch off your own account."
            else:
                self.accounts.set_disabled(target["id"], f.get("off") == "1")
        elif what == "revoke":
            self.accounts.revoke_invite(f.get("ref", ""))
        else:
            return self.send(404, pages.message("Not found", "Nothing here.", u))
        self.send(200, pages.admin(u, self.accounts.users(), self.accounts.open_invites(), link, kind, error))

    def api_post(self, token: str, what: str, raw: bytes) -> None:
        hit = self.lobby.find(token)
        if not hit or hit[1] is None:
            return self.json(404, {"error": "unknown link"})
        game, seat = hit
        if what == "notify-test":
            used, err = game.send_test(seat)
            return self.json(409, {"error": err}) if err else self.json(200, {"sent": used})
        if what not in ("notify", "action", "claim", "survey"):
            return self.json(404, {"error": "not found"})
        try:
            req = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return self.json(400, {"error": "bad request"})
        if not isinstance(req, dict):
            return self.json(400, {"error": "bad request"})
        user = self.user()
        if what == "notify":
            err = game.set_contact(seat, req.get("email"), req.get("ntfy"))
        elif what == "action":
            err = game.move(seat, req.get("kind"), req.get("card"), req.get("targets", []),
                            req.get("extra", []), req.get("version"))
        elif what == "claim":
            err = "Sign in first." if user is None else game.claim(seat, user["id"], user["name"])
        else:
            err = self.survey(game, seat, user, req)
        return self.json(409, {"error": err}) if err else self.json(200, self.seat_view(game, seat, user))

    def survey(self, game: Game, seat: int, user: dict | None, req: dict) -> str | None:
        if not game.state.game_over:
            return "The survey opens when the game ends."
        if game.seats[seat]["kind"] != "human":
            return "Only players can answer."
        answers = clean_survey(req)
        if isinstance(answers, str):
            return answers
        uid = game.seats[seat].get("user") or (user["id"] if user else None)
        self.accounts.save_survey(game.id, seat, uid, game.rules, answers)
        return None


def safe_next(n) -> str:
    """Only same-site paths after signing in (never another site)."""
    if isinstance(n, str) and n.startswith("/") and not n.startswith("//") and "\\" not in n:
        return n
    return "/"


GUIDE = ROOT / "docs" / "guide" / "race-condition-guide.html"
SITE_BAR = ('<nav style="max-width:1100px;margin:0 auto;padding:12px 16px 0;display:flex;gap:16px;'
            'font:14px var(--mono)"><a href="/" style="color:var(--accent)">&larr; home</a>'
            '<span style="color:var(--com)">// rules and strategy guide</span></nav>')


def rules_html() -> bytes:
    """The rules and strategy guide (docs/guide), with a link back to the site."""
    guide = GUIDE.read_text(encoding="utf-8")
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"></head><body>'
            + guide.replace("<!--/theme-->", "<!--/theme-->" + SITE_BAR +
                            '<p style="text-align:center">This guide covers v1. <a href="/rules/v2">Read the v2 rules</a></p>', 1)
            + "</body></html>").encode()


def board_html(token: str) -> bytes:
    """The browser board, with this seat's token baked in (read fresh, so edits show on reload)."""
    online = json.dumps({"token": token})
    return inline_board().replace("/*__ONLINE__*/null", online).encode()


def placeholder_url(url: str) -> bool:
    """example.com/.org/.net are reserved for examples (RFC 2606), so never a real public address."""
    host = (urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in ("example.com", "example.org", "example.net"))


def serve(host: str, port: int, store: Path | None, password: str | None, public_url: str | None,
          bot_delay: float, notify: NotifySettings | None = None) -> ThreadingHTTPServer:
    notify = notify or NotifySettings()
    tick = min(15.0, max(1.0, notify.delay / 4))     # check often enough for short delays
    if public_url and not public_url.startswith(("http://", "https://")):
        raise ValueError("--public-url must start with http:// or https://")
    if public_url and placeholder_url(public_url):
        print(f"warning: ignoring the placeholder public URL {public_url} (set RACE_PUBLIC_URL to your own "
              "address); links will use the address each visitor came in on", file=sys.stderr, flush=True)
        public_url = None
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
