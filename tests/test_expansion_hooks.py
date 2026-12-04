"""The seams kept open for expansions (docs/EXPANSIONS.md): new card kinds, register size,
modules. Nothing here is a game feature yet; these tests keep the seams working."""

import dataclasses
import random

import pytest

from echoes import cards, engine
from echoes.bots import make_bot, play_game
from echoes.cards import RACE_DECK, CardType, Effect
from echoes.config import race_condition
from echoes.engine import CARD_RULES, CardRule, legal_actions, step
from echoes.state import new_game


def test_every_card_kind_has_a_rule():
    assert set(CARD_RULES) == set(cards.KINDS)


def test_a_new_instruction_needs_only_a_card_rule(monkeypatch):
    """A made-up expansion card, ROL: rotate your own register one bit left when loaded."""
    def rol(state, seat, card, targets):
        w = state.config.register_bits
        r = state.registers[seat]
        state.registers[seat] = ((r << 1) | (r >> (w - 1))) & ((1 << w) - 1)

    monkeypatch.setattr(cards, "KINDS", cards.KINDS + ("rotate",))
    monkeypatch.setitem(CARD_RULES, "rotate", CardRule(engine._no_targets, rol))
    deck = RACE_DECK + (CardType("ROL", "rotate", Effect(), Effect(), 2, (1, 2)),)
    s = new_game(3, race_condition(deck=deck), seed=5)
    rol_card = next(i for i, ct in enumerate(s.table) if ct.name == "ROL")
    seat = s.current
    for p in s.players:                       # deal the ROL card to the player on turn
        if rol_card in p.hand:
            p.hand.remove(rol_card)
    if rol_card in s.deck:
        s.deck.remove(rol_card)
    s.players[seat].hand.append(rol_card)
    before = s.registers[seat]
    play = next(a for a in legal_actions(s) if a.kind == "play" and a.card == rol_card)
    step(s, play)
    assert s.registers[seat] == ((before << 1) | (before >> 3)) & 0xF
    play_game(s, [make_bot("greedy") for _ in range(3)], random.Random(1))
    assert s.game_over


@pytest.mark.parametrize("width", [5, 6])
def test_wider_registers_play_to_the_end(width):
    cfg = race_condition(register_bits=width, sheet_deck="all", sheet_distances=(2, 3))
    s = new_game(4, cfg, seed=width)
    assert all(0 <= r < 1 << width for r in s.registers)
    assert any(sh.inp >= 16 or sh.out >= 16 for sh in s.sheet_deck)
    play_game(s, [make_bot("greedy") for _ in range(4)], random.Random(width))
    assert s.game_over and all(0 <= r < 1 << width for r in s.registers)


def test_register_size_is_checked():
    with pytest.raises(ValueError, match="printed program deck"):
        race_condition(register_bits=5)
    with pytest.raises(ValueError, match="fit in 3 bits"):
        race_condition(register_bits=3, sheet_deck="all")      # the base deck has 8-pip data
    with pytest.raises(ValueError, match="2 to 8"):
        race_condition(register_bits=9, sheet_deck="all")
    assert race_condition().register_bits == 4
    assert dataclasses.replace(race_condition(), sheet_deck="all", register_bits=8).register_bits == 8


def test_modules_are_checked_and_split_the_stats(monkeypatch, tmp_path):
    from echoes import config, stats
    from echoes.engine import legal_actions as legal
    from echoes.server import Lobby

    with pytest.raises(ValueError, match="unknown module"):
        race_condition(modules=("events",))
    monkeypatch.setitem(config.KNOWN_MODULES, "events", "System events deck")
    monkeypatch.setitem(config.KNOWN_MODULES, "cores", "Dual-core board")
    with pytest.raises(ValueError, match="twice"):
        race_condition(modules=("events", "events"))
    assert config.edition("1.1", ["events", "cores"]) == "1.1+cores+events"

    lobby = Lobby(tmp_path, bot_delay=0)
    base = lobby.create("race", [("human", "A"), ("human", "B")], seed=1)
    mod = lobby.create("race", [("human", "A"), ("human", "B")], overrides={"modules": ["events"]}, seed=1)
    assert base.rules == config.RULES_VERSION and mod.rules == config.RULES_VERSION + "+events"
    assert Lobby(tmp_path, bot_delay=0).games[mod.id].rules == mod.rules        # survives a reload
    for g in (base, mod):
        while not g.state.game_over:
            a = legal(g.state)[0]
            assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
    recs = stats.records(lobby.games.values(), {})
    assert stats.rules_versions(recs) == [config.RULES_VERSION, config.RULES_VERSION + "+events"]
    assert stats.design(recs, [], config.RULES_VERSION + "+events")["games"] == 1
    assert f"{config.RULES_VERSION}+events,events," in stats.seats_csv(recs)
