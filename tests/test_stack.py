"""Race Condition v2. A round is two passes, one stack run and one choice per seat."""

import json
import random
import urllib.error
import urllib.request

import pytest

from echoes import stats
from echoes.bots import make_bot
from echoes.config import STACK_VERSION, race_condition, race_v2
from echoes.engine import Action, legal_actions, stack_trace, step, validate, winners
from echoes.server import Lobby, board_html
from echoes.sim import patch_impact
from echoes.state import Sheet, new_game
from echoes.webtheme import inline_board
from tests.test_server import http_server, post  # noqa: F401


def play(s, a):
    assert a in legal_actions(s)
    assert validate(s, a.kind, a.card, a.targets, a.extra) == a
    step(s, a)


def loaded():
    """B sends 6 to C, C sends 4 to A, A sends 1 to B."""
    s = new_game(3, race_v2(), seed=7)
    s.order, s.start_seat = [1, 2, 0], 1
    s.registers[0], s.sheets[0] = 3, Sheet(3, 7, 4)
    for p, hand in zip(s.players, ([4, 1, 5, 6, 7], [17, 0, 22, 23, 24], [2, 3, 8, 9, 10])):
        p.hand = hand
    s.deck = [i for i in range(len(s.table)) if not any(i in p.hand for p in s.players)]
    for card in (17, 2, 4):
        play(s, Action("load", card))
    return s


def test_rules_example_lifo_patch_repairs_input_through_two_exchanges():
    s = loaded()
    play(s, Action("xchg", 0, (0,)))
    play(s, Action("xchg", 3, (1,)))
    a = Action("xor", 1, (2,))
    prior = s.clone(keep_log=True)
    rows, sources = stack_trace(s, a)
    assert rows == [[4, 1, 6], [4, 1, 4], [4, 4, 1], [4, 4, 1]]
    assert sources == [2, 0, 1]  # equal values can still change address
    assert s.memory == prior.memory and s.pending == prior.pending and s.players == prior.players
    assert not s.decisions and s.log == prior.log
    play(s, a)
    assert stack_trace(s) == (rows, sources)
    assert s.decisions == [(1, 4), (2, 1), (0, 4)]
    assert patch_impact(s)["repair"] >= 1
    assert s.stats.stolen == 3
    assert legal_actions(s) == [Action("execute"), Action("discard")]
    before = s.registers.copy()
    play(s, Action("discard"))
    play(s, Action("discard"))
    assert s.registers == before and all(p.vp == 0 for p in s.players)
    next_program = s.sheet_deck[-1]
    play(s, Action("execute"))
    assert s.players[0].vp == 4 and s.players[0].program_rounds == (1,)
    assert s.sheets[0] == next_program and s.registers[0] == next_program.inp
    assert s.order == [0, 2, 1] and s.round == 2
    assert not s.pending and s.memory == [None] * 3 and all(len(p.hand) == 5 for p in s.players)


def test_patch_impact_counts_one_swap_that_both_repairs_and_denies():
    s = loaded()
    s.sheets[1], s.registers[1] = Sheet(3, 7, 4), 3
    play(s, Action("xchg", 0, (0,)))  # B gets A's exact match
    play(s, Action("nop", 3))
    play(s, Action("nop", 1))
    assert patch_impact(s) == {"changed": 1, "repair": 1, "deny": 1}


def test_mov_is_ordered_and_reads_updated_source_even_when_zero():
    s = loaded()
    assert stack_trace(s, Action("mov", 22, (2, 0)))[0][-1] == [4, 1, 4]
    assert stack_trace(s, Action("mov", 22, (0, 2)))[0][-1] == [6, 1, 6]
    play(s, Action("mov", 22, (2, 0)))
    play(s, Action("nop", 3))
    play(s, Action("xor", 6, (0,)))
    assert s.decisions == [(1, 1), (2, 0), (0, 0)]
    assert s.stats.stolen == 1 and s.stats.fizzled == 0
    assert s.stats.per_seat[0]["hijacked"] == s.stats.per_seat[2]["hijacks"] == 1


def test_phase_card_and_target_validation():
    s = loaded()
    for bad in [Action("load", 0), Action("commit"), Action("bank"), Action("discard"),
                Action("mov", 0, (1, 2)), Action("mov", 22, (2, 2)), Action("mov", 22, (-1, 0)),
                Action("xor", 0, (3,)), Action("xor", 0, (1,), (1,)), Action("xor", 1, (1,)),
                Action("xchg", 0, (1,)), Action("xchg", 22, (0,)), Action("nop", 17)]:
        assert isinstance(validate(s, bad.kind, bad.card, bad.targets, bad.extra), str)
    with pytest.raises(ValueError):
        race_v2(modules=("secret-locks",))
    assert race_condition().cpu_cycle == "turn"


@pytest.mark.parametrize("n", range(2, 6))
def test_six_rounds_no_lost_or_duplicated_cards(n):
    s = new_game(n, race_v2(), seed=19)
    rng = random.Random(3)
    for turn in range(18 * n):
        assert s.round == turn // (3 * n) + 1
        phase = (turn // n) % 3
        kinds = [{"load"}, {"xor", "mov", "xchg", "nop"}, {"execute", "discard"}][phase]
        assert {a.kind for a in legal_actions(s)} <= kinds
        seat = s.current
        name = "mcfast" if turn == n else "greedy" if seat == 0 else "random"
        play(s, make_bot(name).choose(s.determinize(seat, rng), seat, rng))
        cards = s.deck + s.discard + [c for p in s.players for c in p.hand]
        cards += [c for c in s.memory if c is not None] + [op.card for op in s.pending]
        assert sorted(cards) == list(range(44))
        assert all(p.supply == p.reserve == 0 and 4*p.programs <= p.vp <= 8*p.programs for p in s.players)
    assert s.game_over and not legal_actions(s)
    assert len(s.pending) == n and len(s.memory) == n  # final trace remains visible
    assert s.stats.echoes == 6 * n
    for seat in s.stats.per_seat:
        assert seat["loads"] == seat["executes"] + seat["discards"] == 6
        assert sum(seat[k] for k in ("xor", "mov", "xchg", "nop")) == 6


def test_ties_use_program_count_then_compare_completion_rounds_backwards():
    s = new_game(3, race_v2(), seed=11)
    a, b, c = s.players
    a.vp = b.vp = c.vp = 8
    a.programs, b.programs, c.programs = 1, 2, 2
    a.program_rounds, b.program_rounds, c.program_rounds = (1,), (2, 4), (1, 5)
    assert winners(s) == [1]
    c.program_rounds = (1, 4)
    assert winners(s) == [2]
    b.program_rounds = (1, 4)
    assert winners(s) == [1, 2]
    a.vp = 12
    assert winners(s) == [0]


def test_online_replay_mid_stack_mid_delivery_and_finished(tmp_path):
    g = Lobby(tmp_path, bot_delay=0).create("race2", [("human", c) for c in "ABC"], seed=21)
    assert g.claim(0, 42, "Ann") is None
    rng = random.Random(37)
    while not g.state.game_over:
        a = rng.choice(legal_actions(g.state))
        assert g.move(g.state.current, a.kind, a.card, list(a.targets), version=g.version) is None
        if len(g.history) in (5, 7, 54):
            h = Lobby(tmp_path, bot_delay=0).games[g.id]
            assert h.version == g.version
            for i in range(3):
                assert h.view(i)["state"] == g.view(i)["state"]
            assert h.rules == STACK_VERSION
            g = h
    record = stats.game_record(g, {})
    d = stats.design([record], [], STACK_VERSION)
    assert d["games"] == 1 and d["patches"][0]["who"] == "human" and not d["actions"]
    assert len(d["cards"]) == 1 and d["cards"][0]["per_game"] == 18
    assert [i for i, x in enumerate(record["seats"]) if x["place"] == 1] == winners(g.state)
    assert stats.design([record], [], "1.1")["games"] == 0


def test_http_v2_rejects_stale_moves_and_hides_secrets(http_server):
    httpd, base = http_server
    form = b"preset=race2&seat0=human&seat1=human&seat2=human&password=pw&mod_secret-locks=on"
    assert "/game/" in post(base + "/new", form, "application/x-www-form-urlencoded").url
    assert b"XOR [C]" in urllib.request.urlopen(base + "/rules/v2").read()
    g = next(iter(httpd.RequestHandlerClass.lobby.games.values()))
    cur = g.state.current
    url = f"{base}/api/{g.seats[cur]['token']}"
    v = json.load(urllib.request.urlopen(url + "/state"))
    assert v["preset"] == "race2" and v["overrides"] == {}
    assert "seed" not in json.dumps(v)
    other = (cur + 1) % 3
    assert v["state"]["players"][other]["hand"] == [-1] * 5
    assert v["state"]["sheets"][other] == {"hidden": True}
    card = v["state"]["players"][cur]["hand"][0]
    for bad in ({"kind": "commit"}, {"kind": "load", "card": card, "version": -1},
                {"kind": "load", "card": True}, {"kind": "load", "card": card, "targets": [False]}):
        with pytest.raises(urllib.error.HTTPError) as err:
            post(url + "/action", json.dumps(bad).encode())
        assert err.value.code == 409 and not g.history
    req = dict(kind="load", card=card, version=v["version"])
    reply = json.load(post(url + "/action", json.dumps(req).encode()))
    assert reply["state"]["memory"][other] == card
    assert g.view(other)["state"]["memory"][other] == card


def test_online_and_offline_use_one_self_contained_board():
    html = inline_board()
    assert '<script src=' not in html and 'href="theme.css"' not in html
    assert "function stackTrace" in html and 'name="viewport"' in html
    assert board_html("A" * 24).decode() == html.replace("/*__ONLINE__*/null", json.dumps({"token": "A" * 24}))
