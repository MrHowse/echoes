"""Optional rules chosen at game setup: the lock-and-load and secret-locks modules."""

import json
import urllib.request

from echoes import pages
from echoes.config import RULES_VERSION, race_condition
from echoes.engine import legal_actions, validate
from echoes.server import Lobby
from tests.test_server import http_server, post  # noqa: F401  (pytest fixture)

BOTH = ["lock-and-load", "secret-locks"]


def test_modules_switch_on_their_rules():
    assert race_condition(modules=("lock-and-load",)).bonus_lock == "any"
    assert race_condition(modules=("secret-locks",)).secret_locks == 3
    base = race_condition()
    assert (base.bonus_lock, base.secret_locks) == ("off", 0)


def humans(lobby, n=3, mods=BOTH):
    return lobby.create("race", [("human", f"P{i}") for i in range(n)], {"modules": mods}, seed=21)


def move(g, a):
    assert g.move(g.state.current, a.kind, a.card, list(a.targets), list(a.extra)) is None


def to_bidding(g):
    while not g.state.bidding or g.state.decisions:      # captures are decided before the bidding
        move(g, legal_actions(g.state)[0])


def test_other_players_secret_locks_are_hidden_until_the_reveal():
    g = humans(Lobby(None, bot_delay=0), mods=["secret-locks"])
    assert g.rules == f"{RULES_VERSION}+secret-locks"
    to_bidding(g)
    s = g.state
    first, second = s.order[0], s.order[1]
    bid = max(legal_actions(s), key=lambda a: len(a.targets))
    assert bid.kind == "bid" and len(bid.targets) == 3
    before = [list(tc.cubes) for tc in s.track_cards()]
    move(g, bid)
    mine, theirs = g.view(first)["state"], g.view(second)["state"]
    cubes = lambda st: [c["cubes"] for slot in st["slots"] for c in slot]  # noqa: E731
    assert cubes(theirs) == before                      # the next player sees none of them
    assert theirs["players"][first]["supply"] == s.players[first].supply + 3
    assert cubes(mine) != before and mine["bids"] == [[first, t] for t in bid.targets]
    assert theirs["bids"] == [] and theirs["bidding"] == s.order[1:]
    blob = json.dumps(theirs["log"])
    assert "places locks in secret" in blob and "revealed" not in blob
    while g.state.bidding:
        move(g, legal_actions(g.state)[0])
    after = g.view(second)["state"]
    assert cubes(after) == [list(tc.cubes) for tc in g.state.track_cards()]
    assert any("secret locks revealed" in x for x in after["log"][-4:])


def test_no_lock_turn_with_secret_locks():
    g = humans(Lobby(None, bot_delay=0), mods=["secret-locks"])
    assert all(a.kind != "commit" for a in legal_actions(g.state))
    assert g.move(g.state.current, "commit", None, [0]) == "Not legal right now."


def test_lock_and_load_moves_are_checked_and_replay(tmp_path):
    lobby = Lobby(tmp_path, bot_delay=0)
    g = humans(lobby, mods=["lock-and-load"])
    s = g.state
    while len(s.slots[0]) < 2:                         # a card behind the frozen front one
        move(g, next(a for a in legal_actions(s) if a.kind == "play" and not a.extra))
    front, open_card = s.slots[0][0].card, s.slots[0][1].card
    cur = s.current
    assert g.move(cur, "draw", None, [], [front]) == "Not legal right now."      # frozen
    assert g.move(cur, "draw", None, [], [open_card, open_card]) == "Bad bonus lock."
    supply = s.players[cur].supply
    assert g.move(cur, "draw", None, [], [open_card]) is None
    assert s.players[cur].supply == supply - 1
    assert any(x.endswith(f"draw + lock on {s.name(open_card)}") for x in s.log[-4:])
    # A load may put its bonus lock on the card being loaded.
    while s.decisions:
        move(g, legal_actions(s)[0])
    cur = s.current
    card = next(c for c in s.players[cur].hand if s.table[c].kind == "plain")
    a = validate(s, "play", card, (), (card,))
    assert a.card == card and a.extra == (card,)
    move(g, a)
    tc = next(tc for tc in s.track_cards() if tc.card == card)
    assert tc.cubes[cur] == 2                                    # the auto lock plus the bonus lock
    h = Lobby(tmp_path, bot_delay=0).games[g.id]                 # saved games keep bonus locks
    assert h.state.log == s.log


def test_setup_form_offers_the_options_and_creates_the_game(http_server):  # noqa: F811
    httpd, base = http_server
    html = pages.new_game_form()
    for m in BOTH:
        assert f'name="mod_{m}"' in html
    form = ("preset=race&seat0=human&name0=Ann&seat1=greedy&password=pw"
            "&mod_lock-and-load=on&mod_secret-locks=on").encode()
    r = post(base + "/new", form, "application/x-www-form-urlencoded")
    assert "/game/" in r.url
    lobby = httpd.RequestHandlerClass.lobby
    g = next(iter(lobby.games.values()))
    assert g.rules == f"{RULES_VERSION}+lock-and-load+secret-locks"
    assert g.state.config.bonus_lock == "any" and g.state.config.secret_locks == 3
    tok = g.seats[0]["token"]
    view = json.load(urllib.request.urlopen(f"{base}/api/{tok}/state"))
    assert view["overrides"] == {"modules": BOTH}
    classic = post(base + "/new", b"preset=classic&seat0=human&seat1=greedy&password=pw&mod_secret-locks=on",
                   "application/x-www-form-urlencoded")
    assert "/game/" in classic.url
    assert sum(1 for x in lobby.games.values() if x.state.config.secret_locks) == 1   # race only
