"""The Dec 2026 experiment switches (echoes/config.py): off by default, and each does what it says."""

import random

import pytest

from echoes.bots import make_bot, play_game
from echoes.config import race_condition
from echoes.engine import held_programs, legal_actions, step
from echoes.state import new_game


def test_switches_are_off_by_default():
    cfg = race_condition()
    assert (cfg.bonus_lock, cfg.fetch_swap, cfg.programs_held) == ("off", False, 1)
    s = new_game(3, cfg, seed=1)
    assert all(not a.extra and not a.swap for a in legal_actions(s))


def test_bonus_lock_places_one_more_lock():
    s = new_game(3, race_condition(bonus_lock="any"), seed=2)
    while len(s.slots[0]) < 2:          # two cards in the stack: the front one is frozen
        step(s, next(a for a in legal_actions(s) if a.kind == "play" and not a.extra))
    seat = s.current
    a = next(a for a in legal_actions(s) if a.kind == "draw" and a.extra)
    supply = s.players[seat].supply
    step(s, a)
    assert s.players[seat].supply == supply - 1
    assert "lock on" in a.describe(s)
    fetch_only = new_game(3, race_condition(bonus_lock="fetch"), seed=2)
    assert not any(a.extra for a in legal_actions(fetch_only) if a.kind == "play")


def test_fetch_swap_deals_a_new_program():
    s = new_game(3, race_condition(fetch_swap=True), seed=3)
    seat = s.current
    old, left = s.sheets[seat], len(s.sheet_deck)
    step(s, next(a for a in legal_actions(s) if a.kind == "draw" and a.swap))
    assert s.sheets[seat] is not old and len(s.sheet_deck) == left - 1
    assert s.registers[seat] == s.sheets[seat].inp


def test_two_programs_either_can_be_completed():
    s = new_game(3, race_condition(programs_held=2), seed=4)
    assert all(len(held_programs(s, i)) == 2 for i in range(3))
    seat = 0
    spare = s.spares[seat][0]
    s.registers[seat] = spare.out ^ 1          # one flip away from the spare program
    s.decisions.append((seat, next(c for c, d in enumerate(s.data) if d == 1)))
    vp = s.players[seat].vp
    step(s, next(a for a in legal_actions(s) if a.kind == "execute"))
    assert s.players[seat].vp == vp + spare.bonus and s.players[seat].programs == 1
    assert spare not in s.spares[seat] and len(held_programs(s, seat)) == 2
    assert s.registers[seat] == spare.out                    # not reset while holding two


@pytest.mark.parametrize("ov", [dict(bonus_lock="any"), dict(programs_held=2), dict(fetch_swap=True),
                                dict(bonus_lock="fetch")])
def test_variants_play_to_the_end(ov):
    s = new_game(4, race_condition(**ov), seed=9, keep_log=False)
    play_game(s, [make_bot("greedy") for _ in range(4)], random.Random(9))
    assert s.game_over
    assert all(p.supply >= 0 for p in s.players)


def test_bad_switch_values_are_refused():
    with pytest.raises(ValueError):
        race_condition(bonus_lock="always")
    with pytest.raises(ValueError):
        race_condition(programs_held=0)
