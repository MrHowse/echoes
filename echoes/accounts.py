"""Accounts for the online server (standard library only): invite-only sign-up, password
sign-in, sessions, password resets, and the post-game playtest survey.

Everything lives in one SQLite file next to the saved games (<data>/race.db).
- Passwords: scrypt with a random salt per password.
- Invite, reset and session tokens are random; only their SHA-256 is stored, so a copy of
  the database does not let anyone sign in or use an open invite.
- The first account (an admin) is created with the server password at /setup. Admins make
  invite links and password-reset links; nobody can sign up without one.
- Accounts are optional for playing: a seat link still works for whoever holds it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,20}$")
MIN_PASSWORD = 8
MAX_PASSWORD = 200
SESSION_DAYS = 30
INVITE_DAYS = 7
RESET_HOURS = 48
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
FAIL_LIMIT, FAIL_WINDOW = 8, 15 * 60          # wrong passwords per account before a pause

SURVEY_LENGTH = ("short", "right", "long")
SURVEY_AGAIN = ("yes", "maybe", "no")
SURVEY_TEXT = 2000

SCHEMA = """
CREATE TABLE users (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, pw TEXT NOT NULL,
  admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), created REAL NOT NULL,
  expires REAL NOT NULL);
CREATE TABLE links (
  token TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('invite', 'reset')),
  user_id INTEGER REFERENCES users(id), made_by INTEGER REFERENCES users(id),
  created REAL NOT NULL, expires REAL NOT NULL, used REAL);
CREATE TABLE surveys (
  game TEXT NOT NULL, seat INTEGER NOT NULL, user_id INTEGER REFERENCES users(id), rules TEXT,
  fun INTEGER, clarity INTEGER, length TEXT, again TEXT, confusing TEXT, comments TEXT,
  created REAL NOT NULL, updated REAL NOT NULL, PRIMARY KEY (game, seat));
"""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, h = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), h)


def password_problem(pw) -> str | None:
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD:
        return f"Passwords need at least {MIN_PASSWORD} characters."
    if len(pw) > MAX_PASSWORD:
        return "That password is too long."
    return None


def name_problem(name) -> str | None:
    if not isinstance(name, str) or not NAME_RE.match(name):
        return "Usernames are 3 to 20 letters, digits, - or _."
    return None


def clean_survey(req: dict) -> dict | str:
    """Validate survey answers. Every field is optional, but at least one must be given."""
    out: dict = {}
    for k in ("fun", "clarity"):
        v = req.get(k)
        if v in (None, ""):
            out[k] = None
        elif isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5:
            out[k] = v
        else:
            return f"{k} must be 1 to 5."
    for k, allowed in (("length", SURVEY_LENGTH), ("again", SURVEY_AGAIN)):
        v = req.get(k)
        if v in (None, ""):
            out[k] = None
        elif v in allowed:
            out[k] = v
        else:
            return f"{k} must be one of {', '.join(allowed)}."
    for k in ("confusing", "comments"):
        v = req.get(k)
        if v in (None, ""):
            out[k] = None
        elif isinstance(v, str) and len(v) <= SURVEY_TEXT:
            out[k] = v.strip() or None
        else:
            return f"{k} must be text of at most {SURVEY_TEXT} characters."
    if all(v is None for v in out.values()):
        return "Answer at least one question."
    return out


class Accounts:
    def __init__(self, path: Path | None):
        self.db = sqlite3.connect(":memory:" if path is None else str(path), check_same_thread=False,
                                  isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.fails: dict[str, list[float]] = {}
        with self.lock:
            if path is not None:
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            if self.db.execute("PRAGMA user_version").fetchone()[0] == 0:
                self.db.executescript("BEGIN;" + SCHEMA + "PRAGMA user_version=1; COMMIT;")

    def _all(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args=()) -> dict | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    def _run(self, sql: str, args=()) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    # ---- users ---------------------------------------------------------------
    def user_count(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM users")["n"]

    def users(self) -> list[dict]:
        return self._all("SELECT id, name, admin, disabled, created FROM users ORDER BY name")

    def user(self, uid) -> dict | None:
        return self._one("SELECT id, name, admin, disabled, created FROM users WHERE id = ?", (uid,))

    def by_name(self, name: str) -> dict | None:
        return self._one("SELECT id, name, admin, disabled, created FROM users WHERE name = ?", (name,))

    def names(self) -> dict[int, str]:
        return {u["id"]: u["name"] for u in self.users()}

    def create_user(self, name, password, admin: bool = False) -> int | str:
        err = name_problem(name) or password_problem(password)
        if err:
            return err
        try:
            return self._run("INSERT INTO users (name, pw, admin, created) VALUES (?, ?, ?, ?)",
                             (name, hash_password(password), int(admin), time.time()))
        except sqlite3.IntegrityError:
            return "That username is taken."

    def set_disabled(self, uid: int, disabled: bool) -> None:
        self._run("UPDATE users SET disabled = ? WHERE id = ?", (int(disabled), uid))
        if disabled:
            self._run("DELETE FROM sessions WHERE user_id = ?", (uid,))

    # ---- signing in ------------------------------------------------------------
    def login(self, name, password, now: float | None = None) -> dict | str:
        now = time.time() if now is None else now
        if not isinstance(name, str) or not isinstance(password, str) or len(password) > MAX_PASSWORD:
            return "Wrong username or password."
        key = name.lower()
        recent = [t for t in self.fails.get(key, []) if now - t < FAIL_WINDOW]
        if len(recent) >= FAIL_LIMIT:
            return "Too many wrong passwords. Wait 15 minutes and try again."
        row = self._one("SELECT * FROM users WHERE name = ?", (name,))
        ok = row is not None and check_password(password, row["pw"])
        if not ok or row["disabled"]:
            if not ok:
                self.fails[key] = recent + [now]
            return "Wrong username or password." if not ok else "This account is switched off."
        self.fails.pop(key, None)
        return self.user(row["id"])

    def new_session(self, uid: int, now: float | None = None) -> str:
        now = time.time() if now is None else now
        token = secrets.token_urlsafe(32)
        self._run("INSERT INTO sessions VALUES (?, ?, ?, ?)", (_digest(token), uid, now, now + SESSION_DAYS * 86400))
        return token

    def session_user(self, token, now: float | None = None) -> dict | None:
        if not isinstance(token, str) or not 20 <= len(token) <= 100:
            return None
        now = time.time() if now is None else now
        row = self._one("SELECT u.id, u.name, u.admin, u.disabled, u.created, s.expires FROM sessions s "
                        "JOIN users u ON u.id = s.user_id WHERE s.token = ?", (_digest(token),))
        if row is None or row["expires"] < now or row["disabled"]:
            return None
        row.pop("expires")
        return row

    def end_session(self, token) -> None:
        if isinstance(token, str):
            self._run("DELETE FROM sessions WHERE token = ?", (_digest(token),))

    # ---- invite and reset links -------------------------------------------------
    def make_link(self, kind: str, made_by: int, user_id: int | None = None, now: float | None = None) -> str:
        now = time.time() if now is None else now
        life = INVITE_DAYS * 86400 if kind == "invite" else RESET_HOURS * 3600
        token = secrets.token_urlsafe(24)
        self._run("INSERT INTO links (token, kind, user_id, made_by, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
                  (_digest(token), kind, user_id, made_by, now, now + life))
        return token

    def link(self, kind: str, token, now: float | None = None) -> dict | None:
        if not isinstance(token, str) or not 20 <= len(token) <= 100:
            return None
        now = time.time() if now is None else now
        row = self._one("SELECT * FROM links WHERE token = ? AND kind = ?", (_digest(token), kind))
        if row is None or row["used"] is not None or row["expires"] < now:
            return None
        return row

    def open_invites(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        return self._all("SELECT l.created, l.expires, substr(l.token, 1, 12) AS ref, u.name AS made_by FROM links l "
                         "LEFT JOIN users u ON u.id = l.made_by WHERE l.kind = 'invite' AND l.used IS NULL "
                         "AND l.expires >= ? ORDER BY l.created", (now,))

    def revoke_invite(self, ref: str) -> None:
        if isinstance(ref, str) and re.fullmatch(r"[0-9a-f]{12}", ref):
            self._run("UPDATE links SET used = ? WHERE kind = 'invite' AND used IS NULL AND token LIKE ?",
                      (time.time(), ref + "%"))

    def accept_invite(self, token, name, password) -> int | str:
        with self.lock:   # one sign-up per invite, even if two arrive together
            row = self.db.execute("SELECT * FROM links WHERE token = ? AND kind = 'invite'", (_digest(token),)).fetchone() \
                if isinstance(token, str) else None
            if row is None or row["used"] is not None or row["expires"] < time.time():
                return "This invite link has expired or has already been used."
            err = name_problem(name) or password_problem(password)
            if err:
                return err
            try:
                self.db.execute("BEGIN")
                uid = self.db.execute("INSERT INTO users (name, pw, admin, created) VALUES (?, ?, 0, ?)",
                                      (name, hash_password(password), time.time())).lastrowid
                self.db.execute("UPDATE links SET used = ?, user_id = ? WHERE token = ?", (time.time(), uid, row["token"]))
                self.db.execute("COMMIT")
            except sqlite3.IntegrityError:
                self.db.execute("ROLLBACK")
                return "That username is taken."
            return uid

    def use_reset(self, token, password) -> int | str:
        err = password_problem(password)
        if err:
            return err
        with self.lock:
            row = self.db.execute("SELECT * FROM links WHERE token = ? AND kind = 'reset'", (_digest(token),)).fetchone() \
                if isinstance(token, str) else None
            if row is None or row["used"] is not None or row["expires"] < time.time():
                return "This reset link has expired or has already been used."
            self.db.execute("BEGIN")
            self.db.execute("UPDATE users SET pw = ? WHERE id = ?", (hash_password(password), row["user_id"]))
            self.db.execute("UPDATE links SET used = ? WHERE token = ?", (time.time(), row["token"]))
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))   # sign out everywhere
            self.db.execute("COMMIT")
            self.fails.clear()
            return row["user_id"]

    # ---- playtest survey -------------------------------------------------------------
    def save_survey(self, game: str, seat: int, user_id: int | None, rules: str | None, answers: dict) -> None:
        now = time.time()
        a = answers
        self._run("INSERT INTO surveys (game, seat, user_id, rules, fun, clarity, length, again, confusing, comments, "
                  "created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (game, seat) DO UPDATE SET "
                  "user_id = excluded.user_id, fun = excluded.fun, clarity = excluded.clarity, length = excluded.length, "
                  "again = excluded.again, confusing = excluded.confusing, comments = excluded.comments, "
                  "updated = excluded.updated",
                  (game, seat, user_id, rules, a["fun"], a["clarity"], a["length"], a["again"], a["confusing"],
                   a["comments"], now, now))

    def survey(self, game: str, seat: int) -> dict | None:
        return self._one("SELECT fun, clarity, length, again, confusing, comments FROM surveys WHERE game = ? AND seat = ?",
                         (game, seat))

    def surveys(self) -> list[dict]:
        return self._all("SELECT s.*, u.name AS user FROM surveys s LEFT JOIN users u ON u.id = s.user_id "
                         "ORDER BY s.updated")
