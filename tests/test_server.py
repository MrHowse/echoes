"""Online server: secrecy of hidden information, move checking, persistence, HTTP."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from echoes.engine import legal_actions
from echoes.server import Game, Lobby, serve


def two_humans(lobby, bots=("greedy",)):
    return lobby.create("race", [("human", "Ann"), ("human", "Bo")] + [(b, "") for b in bots], seed=11)


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_view_hides_other_hands_programs_and_seed():
    lobby = Lobby(None, bot_delay=0)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo"), ("greedy", "")], seed=987654321)
    v = g.view(0)
    st = v["state"]
    assert st["players"][0]["hand"] == list(g.state.players[0].hand)
    assert st["players"][1]["hand"] == [-1] * len(g.state.players[1].hand)
    assert set(st["deck"]) <= {-1}
    assert st["sheets"][0]["out"] == g.state.sheets[0].out
    assert st["sheets"][1] == {"hidden": True}
    blob = json.dumps(v)
    assert "seed" not in blob and str(g.seed) not in blob
    for s in g.seats:                     # no seat token leaks into a view
        assert s["token"] not in blob
    assert g.admin not in blob


def test_moves_are_checked():
    lobby = Lobby(None, bot_delay=0)
    g = two_humans(lobby, bots=())
    cur = g.state.current
    other = 1 - cur
    assert g.move(other, "draw", None, []) == "It is not your turn."
    assert g.move(cur, "play", 9999, []) == "That card is not in your hand."
    assert g.move(cur, "commit", None, [1, 2, 3, 4, 5]) == "Bad targets."
    assert g.move(cur, "teleport", None, []) == "Unknown move."
    assert g.move(cur, "draw", None, []) is None
    assert g.state.current != cur


def test_bots_move_on_their_own_and_game_finishes():
    lobby = Lobby(None, bot_delay=0)
    g = lobby.create("race", [("human", "Ann"), ("greedy", ""), ("random", "")], seed=3)
    rng_moves = 0
    while not g.state.game_over:
        assert wait_for(lambda: g.state.game_over or g.seats[g.state.current]["kind"] == "human")
        if g.state.game_over:
            break
        a = legal_actions(g.state)[0]
        assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
        rng_moves += 1
    assert g.state.game_over and rng_moves > 5


def test_saved_games_replay_identically(tmp_path):
    lobby = Lobby(tmp_path, bot_delay=0)
    g = two_humans(lobby, bots=())
    for _ in range(12):
        a = legal_actions(g.state)[-1]
        assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
    again = Lobby(tmp_path, bot_delay=0)
    h = again.games[g.id]
    assert h.state.log == g.state.log
    assert [p.hand for p in h.state.players] == [p.hand for p in g.state.players]
    assert again.find(g.seats[0]["token"])[1] == 0


def test_games_saved_before_the_printed_program_deck_still_replay(tmp_path):
    """Version-1 saves were dealt from all 160 programs; they must replay as dealt."""
    lobby = Lobby(tmp_path, bot_delay=0)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], overrides={"sheet_deck": "all"}, seed=11)
    for _ in range(30):
        a = legal_actions(g.state)[-1]
        assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
    path = tmp_path / f"{g.id}.json"
    old = json.loads(path.read_text())
    old.pop("version")
    old["overrides"] = {}
    path.write_text(json.dumps(old))
    h = Lobby(tmp_path, bot_delay=0).games[g.id]
    assert h.state.log == g.state.log and h.state.config.sheet_deck == "all"
    assert two_humans(Lobby(None, bot_delay=0), bots=()).state.config.sheet_deck == "printed"


def test_unknown_or_malformed_tokens():
    lobby = Lobby(None, bot_delay=0)
    assert lobby.find("nope") is None
    assert lobby.find("../../etc/passwd") is None
    assert lobby.find("A" * 30) is None


@pytest.fixture
def http_server(tmp_path):
    httpd = serve("127.0.0.1", 0, tmp_path, "pw", None, 0.0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield httpd, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(url, data, ctype="application/json"):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype}, method="POST")
    return urllib.request.urlopen(req)


def test_http_flow(http_server):
    httpd, base = http_server
    form = b"preset=race&seat0=human&name0=Ann&seat1=human&name1=Bo&password=wrong"
    with pytest.raises(urllib.error.HTTPError) as e:
        post(base + "/new", form, "application/x-www-form-urlencoded")
    assert e.value.code == 403
    lobby = httpd.RequestHandlerClass.lobby
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=5)
    tok = g.seats[g.state.current]["token"]
    page = urllib.request.urlopen(f"{base}/play/{tok}").read().decode()
    assert '{"token": "' + tok in page and "/*__ENGINE__*/" not in page
    view = json.load(urllib.request.urlopen(f"{base}/api/{tok}/state"))
    assert view["seat"] == g.state.current
    r = json.load(post(f"{base}/api/{tok}/action", json.dumps({"kind": "draw", "targets": []}).encode()))
    assert r["version"] == 1
    with pytest.raises(urllib.error.HTTPError) as e:     # same seat again: not their turn
        post(f"{base}/api/{tok}/action", json.dumps({"kind": "draw", "targets": []}).encode())
    assert e.value.code == 409
    admin = urllib.request.urlopen(f"{base}/game/{g.admin}").read().decode()
    assert g.seats[0]["token"] in admin
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"{base}/game/{tok}")      # a seat link is not the admin link
