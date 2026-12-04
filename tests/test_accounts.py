"""Accounts, sign-in pages, seat claiming, the playtest survey, stats and exports."""

import csv
import io
import json
import random
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

import pytest

from echoes.accounts import Accounts, check_password, clean_survey, hash_password
from echoes.bots import play_game, make_bot
from echoes.config import race_condition
from echoes.engine import legal_actions
from echoes.server import Game, Lobby, serve
from echoes.state import new_game
from echoes import stats

PW = "server-pw"


# ---- the store ------------------------------------------------------------------------

def test_passwords_are_salted_scrypt():
    a, b = hash_password("hunter2hunter2"), hash_password("hunter2hunter2")
    assert a != b and a.startswith("scrypt$")
    assert check_password("hunter2hunter2", a) and not check_password("hunter2hunter3", a)
    assert not check_password("x", "garbage")


def test_invites_work_once_and_names_are_unique():
    acc = Accounts(None)
    admin = acc.create_user("peter", "password1", admin=True)
    tok = acc.make_link("invite", admin)
    assert acc.accept_invite(tok, "Peter", "password1") == "That username is taken."   # case-insensitive
    uid = acc.accept_invite(tok, "ann", "password1")
    assert isinstance(uid, int)
    assert "expired or has already been used" in acc.accept_invite(tok, "bo", "password1")
    assert "3 to 20" in acc.accept_invite(acc.make_link("invite", admin), "a b", "password1")
    assert "at least 8" in acc.accept_invite(acc.make_link("invite", admin), "bob", "short")


def test_wrong_passwords_pause_the_account():
    acc = Accounts(None)
    acc.create_user("ann", "password1")
    for _ in range(8):
        assert acc.login("ann", "nope", now=1000.0) == "Wrong username or password."
    assert "Too many" in acc.login("ann", "password1", now=1001.0)
    assert acc.login("ann", "password1", now=1000.0 + 16 * 60)["name"] == "ann"


def test_reset_signs_out_everywhere_and_switched_off_cannot_sign_in():
    acc = Accounts(None)
    admin = acc.create_user("peter", "password1", admin=True)
    uid = acc.create_user("ann", "password1")
    s = acc.new_session(uid)
    assert acc.session_user(s)["name"] == "ann"
    assert acc.use_reset(acc.make_link("reset", admin, uid), "password2") == uid
    assert acc.session_user(s) is None
    assert acc.login("ann", "password2")["name"] == "ann"
    acc.set_disabled(uid, True)
    assert acc.login("ann", "password2") == "This account is switched off."


def test_tokens_are_stored_hashed(tmp_path):
    acc = Accounts(tmp_path / "race.db")
    uid = acc.create_user("ann", "password1", admin=True)
    secrets = [acc.new_session(uid), acc.make_link("invite", uid)]
    dump = "\n".join(acc.db.iterdump())
    assert not any(s in dump for s in secrets) and "password1" not in dump


def test_survey_answers_are_checked():
    assert clean_survey({"fun": 4, "length": "long", "comments": " fun "}) == dict(
        fun=4, clarity=None, length="long", again=None, confusing=None, comments="fun")
    assert "1 to 5" in clean_survey({"fun": 6})
    assert "1 to 5" in clean_survey({"fun": True})
    assert "length" in clean_survey({"length": "eternal"})
    assert "at least one" in clean_survey({})
    assert "2000" in clean_survey({"comments": "x" * 2001})


# ---- per-seat stats agree with the game totals -------------------------------------------

@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_per_seat_counters_add_up(n):
    s = new_game(n, race_condition(), seed=40 + n, keep_log=False)
    play_game(s, [make_bot("greedy") for _ in range(n)], random.Random(n))
    per, st = s.stats.per_seat, s.stats
    assert sum(p["captures"] for p in per) == st.echoes - st.fizzled
    assert sum(p["hijacks"] for p in per) == sum(p["hijacked"] for p in per) == st.stolen
    assert sum(p["lost"] for p in per) == st.fizzled
    assert all(p["executes"] + p["banks"] == p["captures"] for p in per)
    assert sum(p["loads"] for p in per) == st.actions["play"]
    assert sum(p["placements"] for p in per) == st.actions["commit"]


# ---- HTTP --------------------------------------------------------------------------------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    """A browser: keeps cookies; does not follow redirects so tests can see them."""

    def __init__(self, base):
        self.base, self.jar = base, CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, method, path, data=None, json_body=None, headers=None):
        body, h = None, dict(headers or {})
        if data is not None:
            body = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if json_body is not None:
            body = json.dumps(json_body).encode()
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base + path, data=body, headers=h, method=method)
        try:
            with self.op.open(r) as resp:
                return resp.status, resp.read().decode(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), dict(e.headers)

    get = lambda self, p, **k: self.req("GET", p, **k)          # noqa: E731
    post = lambda self, p, d=None, **k: self.req("POST", p, data=d, **k)   # noqa: E731


@pytest.fixture
def site(tmp_path):
    httpd = serve("127.0.0.1", 0, tmp_path, PW, None, 0.0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield httpd, base
    httpd.shutdown()


def link_token(html, base, kind):
    """The token of the invite or reset link shown on /admin (as a link and a copy button)."""
    import re
    tokens = set(re.findall(re.escape(f"{base}/{kind}/") + r"([A-Za-z0-9_-]+)", html))
    assert len(tokens) == 1, tokens
    return tokens.pop()


def admin_client(base):
    c = Client(base)
    code, _, h = c.post("/setup", dict(server_password=PW, name="peter", password="password1", password2="password1"))
    assert code == 303 and "rc_session=" in h["Set-Cookie"] and "HttpOnly" in h["Set-Cookie"]
    return c


def invite(admin, base, name):
    code, html, _ = admin.post("/admin/invite")
    link = link_token(html, base, "join")
    c = Client(base)
    assert c.get(f"/join/{link}")[0] == 200
    code, _, _ = c.post(f"/join/{link}", dict(name=name, password="password1", password2="password1"))
    assert code == 303
    return c, link


def test_first_admin_then_invites(site):
    httpd, base = site
    anon = Client(base)
    assert "Create the first (admin) account" in anon.get("/")[1]
    assert anon.post("/setup", dict(server_password="wrong", name="peter", password="password1", password2="password1"))[0] == 403
    admin = admin_client(base)
    assert "signed in as" in admin.get("/")[1] and "peter" in admin.get("/")[1]
    assert anon.get("/setup")[0] == 404                         # only once
    ann, link = invite(admin, base, "ann")
    assert anon.get(f"/join/{link}")[0] == 404                  # used
    assert ann.get("/admin")[0] == 403 and ann.get("/stats")[0] == 403 and ann.get("/export/seats.csv")[0] == 403
    assert anon.get("/me")[0] == 303 and anon.get("/leaderboard")[0] == 303
    assert ann.get("/leaderboard")[0] == 200


def test_sign_in_out_and_other_sites_cannot_post(site):
    _, base = site
    admin_client(base)
    c = Client(base)
    assert c.post("/login", dict(name="peter", password="nope"))[0] == 403
    code, _, h = c.post("/login", dict(name="peter", password="password1", next="/me"))
    assert code == 303 and h["Location"] == "/me"
    assert c.post("/login", dict(name="peter", password="password1", next="//evil.example"))[2]["Location"] == "/"
    assert c.post("/logout", headers={"Origin": "https://evil.example"})[0] == 403
    assert c.post("/logout", headers={"Origin": "null"})[0] == 403
    assert c.post("/logout", headers={"Sec-Fetch-Site": "cross-site", "Origin": base})[0] == 403
    assert c.req("POST", "/api/nope/action", json_body={}, headers={"Sec-Fetch-Site": "same-site"})[0] == 403
    assert "signed in as" in c.get("/")[1]
    c.post("/logout", headers={"Origin": base, "Sec-Fetch-Site": "same-origin"})
    assert "signed in as" not in c.get("/")[1]


def test_reset_link_and_switch_off(site):
    _, base = site
    admin = admin_client(base)
    ann, _ = invite(admin, base, "ann")
    uid = [u for u in site[0].RequestHandlerClass.lobby.accounts.users() if u["name"] == "ann"][0]["id"]
    html = admin.post("/admin/reset", dict(uid=uid))[1]
    link = link_token(html, base, "reset")
    assert Client(base).post(f"/reset/{link}", dict(password="newpass99", password2="newpass99"))[0] == 303
    assert "signed in as" not in ann.get("/")[1]                # old session ended
    admin.post("/admin/disable", dict(uid=uid, off="1"))
    assert "switched off" in Client(base).post("/login", dict(name="ann", password="newpass99"))[1]


def test_games_on_accounts_claiming_and_survey(site):
    httpd, base = site
    lobby = httpd.RequestHandlerClass.lobby
    admin = admin_client(base)
    ann, _ = invite(admin, base, "ann")
    assert "No account called @nobody" in admin.post("/new", dict(preset="race", seat0="human", name0="@peter",
                                                                  seat1="human", name1="@nobody"))[1]
    code, _, h = admin.post("/new", dict(preset="race", seat0="human", name0="@peter", seat1="human", name1="Guest"))
    assert code == 303                                          # signed in: no server password needed
    g = lobby.games[[k for k in lobby.games][-1]]
    assert g.seats[0]["user"] and "user" not in g.seats[1] and g.creator == g.seats[0]["user"]
    home = admin.get("/")[1]
    assert g.id in home and f"/play/{g.seats[0]['token']}" in home and f"/game/{g.admin}" in home

    t1 = g.seats[1]["token"]
    v = json.loads(ann.get(f"/api/{t1}/state")[1])
    assert v["account"]["canClaim"] and v["account"]["you"] == "ann" and v["survey"] is None
    assert json.loads(Client(base).get(f"/api/{t1}/state")[1])["account"]["canClaim"] is False
    code, body, _ = ann.req("POST", f"/api/{t1}/claim", json_body={})
    assert code == 200 and json.loads(body)["account"]["seatUser"] == "ann"
    assert "another account" in admin.req("POST", f"/api/{t1}/claim", json_body={})[1]
    assert g.id in ann.get("/")[1]

    assert "when the game ends" in ann.req("POST", f"/api/{t1}/survey", json_body={"fun": 5})[1]
    while not g.state.game_over:
        a = legal_actions(g.state)[0]
        assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
    assert g.finished is not None
    code, body, _ = ann.req("POST", f"/api/{t1}/survey", json_body={"fun": 4, "clarity": 2, "length": "long",
                                                                   "again": "yes", "confusing": "KILL ties <b>"})
    assert code == 200 and json.loads(body)["survey"]["answers"]["clarity"] == 2
    assert Client(base).req("POST", f"/api/{t1}/survey", json_body={"fun": 9})[0] == 409

    me = ann.get("/me")[1]
    assert g.id in me and "programs per game" in me
    board = ann.get("/leaderboard")[1]
    assert "ann" in board and "peter" in board
    design = admin.get("/stats")[1]
    assert "seat_balance" in design and "KILL ties &lt;b&gt;" in design and "<b>" not in design.split("KILL ties")[1][:5]
    seats = list(csv.DictReader(io.StringIO(admin.get("/export/seats.csv")[1])))
    assert {r["user"] for r in seats} == {"peter", "ann"} and all(r["rules"] == "1.1" for r in seats)
    sv = list(csv.DictReader(io.StringIO(admin.get("/export/surveys.csv")[1])))
    assert sv[0]["user"] == "ann" and sv[0]["length"] == "long"
    games = json.loads(admin.get("/export/games.json")[1])
    assert games[0]["seed"] == g.seed and len(games[0]["history"]) == len(g.history)
    assert g.seats[0]["token"] not in json.dumps(games) and g.admin not in json.dumps(games)


def test_unfinished_games_never_reach_the_exports(tmp_path):
    lobby = Lobby(tmp_path, bot_delay=0)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=3)
    assert stats.records(lobby.games.values(), {}) == []
    assert stats.games_json(lobby.games.values(), []) == []


def test_old_saves_get_a_rules_version(tmp_path):
    lobby = Lobby(tmp_path, bot_delay=0)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], overrides={"sheet_deck": "all"}, seed=11)
    path = tmp_path / f"{g.id}.json"
    old = json.loads(path.read_text())
    for k in ("version", "rules", "build", "creator", "finished"):
        old.pop(k)
    old["overrides"] = {}
    path.write_text(json.dumps(old))
    again = Lobby(tmp_path, bot_delay=0).games[g.id]
    assert again.rules == "1.0" and again.finished is None and again.creator is None
    fresh = Lobby(None, bot_delay=0).create("race", [("human", "A"), ("human", "B")])
    assert fresh.rules == "1.1"


def test_every_page_links_to_the_rules(site):
    httpd, base = site
    anon = Client(base)
    code, html, _ = anon.get("/rules")
    assert code == 200 and "Strategy guide" in html and '<a href="/" style="color:var(--accent)">&larr; home</a>' in html
    assert html.index("&larr; home") < html.index("The 60-second version")
    for path in ("/", "/login", "/setup", "/nope"):
        assert 'href="/rules"' in anon.get(path)[1], path
    admin = admin_client(base)
    for path in ("/", "/me", "/leaderboard", "/stats", "/admin"):
        assert 'href="/rules"' in admin.get(path)[1], path
    admin.post("/new", dict(preset="race", seat0="human", name0="@peter", seat1="greedy"))
    g = list(httpd.RequestHandlerClass.lobby.games.values())[-1]
    assert 'href="/rules"' in admin.get(f"/game/{g.admin}")[1]
    assert 'id="rulesLink" href="/rules"' in admin.get(f"/play/{g.seats[0]['token']}")[1]
    html = admin.post("/admin/invite")[1]
    link = link_token(html, base, "join")
    assert 'href="/rules"' in Client(base).get(f"/join/{link}")[1]


def test_links_are_clickable_and_never_a_placeholder(tmp_path, capsys):
    from echoes.server import placeholder_url
    assert placeholder_url("https://rc.example.com") and placeholder_url("http://example.org/x")
    assert not placeholder_url("https://rc.zombuzz.com") and not placeholder_url("https://notexample.com")
    httpd = serve("127.0.0.1", 0, tmp_path, PW, "https://rc.example.com", 0.0)
    assert "placeholder" in capsys.readouterr().err
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        admin = admin_client(base)
        admin.post("/new", dict(preset="race", seat0="human", name0="@peter", seat1="human", name1="Bo"))
        g = list(httpd.RequestHandlerClass.lobby.games.values())[-1]
        html = admin.get(f"/game/{g.admin}")[1]
        assert "example.com" not in html
        for s in g.seats:
            url = f"{base}/play/{s['token']}"
            assert f'<a href="{url}" target="_blank"' in html and f'data-copy="{url}"' in html
        invite = admin.post("/admin/invite")[1]
        assert f'<a href="{base}/join/' in invite and "data-copy=" in invite
    finally:
        httpd.shutdown()
