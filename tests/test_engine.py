import random
from dataclasses import replace

import pytest

from echoes.bots import GreedyBot, RandomBot, play_game
from echoes.config import GameConfig
from echoes.engine import Action, claimant, legal_actions, step
from echoes.state import GameState, TrackCard, new_game


def total_cards(s: GameState) -> int:
    return len(s.deck) + len(s.discard) + len(s.track_cards()) + sum(len(p.hand) for p in s.players)


def cubes_of(s: GameState, seat: int) -> int:
    p = s.players[seat]
    return p.supply + p.reserve + sum(tc.cubes[seat] for tc in s.track_cards())


def card_named(s: GameState, name: str) -> int:
    return next(i for i, ct in enumerate(s.table) if ct.name == name)


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_random_games_conserve_cards_and_cubes(n):
    rng = random.Random(n)
    for g in range(15):
        s = new_game(n, seed=g, keep_log=False)
        deck_size = total_cards(s)
        bots = [RandomBot() for _ in range(n)]
        while not s.game_over:
            acts = legal_actions(s)
            assert acts
            step(s, bots[s.current].choose(s.determinize(s.current, rng), s.current, rng))
            assert total_cards(s) == deck_size
            for i in range(n):
                assert cubes_of(s, i) == s.config.cube_cap
        assert not s.track_cards()  # final cascade empties the track


def test_same_seed_same_game():
    def run():
        s = new_game(3, seed=42)
        play_game(s, [RandomBot()] * 3, random.Random(0))
        return s.log
    assert run() == run()


def test_determinize_hides_only_hidden_info():
    s = new_game(4, seed=1)
    d = s.determinize(0, random.Random(5))
    assert d.players[0].hand == s.players[0].hand
    assert sorted(d.deck + sum((p.hand for p in d.players[1:]), [])) == \
        sorted(s.deck + sum((p.hand for p in s.players[1:]), []))
    assert [len(p.hand) for p in d.players] == [len(p.hand) for p in s.players]


def _tc(owner, cubes):
    return TrackCard(card=0, owner=owner, cubes=cubes)


def test_claimant_rules():
    s = new_game(3, seed=0)
    assert claimant(_tc(0, [1, 0, 0]), s) == 0
    assert claimant(_tc(0, [1, 2, 0]), s) == 1          # stolen
    assert claimant(_tc(0, [2, 2, 0]), s) == 0          # owner wins ties
    assert claimant(_tc(0, [1, 2, 2]), s) is None       # tie without owner fizzles
    s2 = new_game(3, replace(GameConfig(), tie_rule="owner_then_seat"), seed=0)
    assert claimant(_tc(0, [1, 2, 2]), s2) == 1         # next seat after owner
    s3 = new_game(3, replace(GameConfig(), echo_to_owner=True), seed=0)
    assert claimant(_tc(0, [0, 5, 0]), s3) == 0         # pure A


def test_card_echoes_after_track_length_rounds_and_can_be_stolen():
    cfg = replace(GameConfig(), rounds=5, turns_per_round=1, track_length=2)
    s = new_game(2, cfg, seed=3)
    wf = card_named(s, "Windfall")
    # put a Windfall in A's hand
    for p in s.players:
        if wf in p.hand:
            p.hand.remove(wf)
    if wf in s.deck:
        s.deck.remove(wf)
    s.players[0].hand.append(wf)
    step(s, Action("play", wf))                 # R1 A plays Windfall (stake 1)
    step(s, Action("commit", None, (wf, wf)))   # R1 B commits 2 -> B leads
    assert s.find(wf) == (1, 0)                 # entered slot 1 at round end
    b_vp = s.players[1].vp
    step(s, Action("draw")); step(s, Action("draw"))   # R2
    assert s.find(wf) == (2, 0)
    step(s, Action("draw")); step(s, Action("draw"))   # R3: echoes now
    assert s.find(wf) is None
    assert s.players[1].vp == b_vp + 6
    assert s.stats.stolen == 1


def test_manipulations_resolve_at_round_end_in_order():
    cfg = replace(GameConfig(), turns_per_round=1, track_length=2)
    s = new_game(2, cfg, seed=4)
    a_card, rush = s.players[0].hand[0], card_named(s, "Rush")
    for p in s.players:
        if rush in p.hand:
            p.hand.remove(rush)
    if rush in s.deck:
        s.deck.remove(rush)
    s.players[0].hand[0] = card_named(s, "Harvest")
    harvest = s.players[0].hand[0]
    if harvest in s.deck:
        s.deck.remove(harvest)
    s.players[1].hand.append(rush)
    step(s, Action("play", harvest))
    step(s, Action("play", rush, (harvest,)))   # pending until round end
    # round ended: Rush moved Harvest Incoming -> slot 1, then shift -> slot 2
    assert s.find(harvest)[0] == 2
    assert not s.pending


def test_greedy_beats_random():
    rng = random.Random(0)
    wins = 0
    for g in range(30):
        s = new_game(2, seed=g, keep_log=False)
        bots = [GreedyBot(), RandomBot()] if g % 2 == 0 else [RandomBot(), GreedyBot()]
        play_game(s, bots, rng)
        greedy = 0 if g % 2 == 0 else 1
        wins += s.players[greedy].vp > s.players[1 - greedy].vp
    assert wins >= 22  # sanity: the heuristic bot should be clearly better


def _play_out(cfg, n=4, seed=0):
    rng = random.Random(seed)
    s = new_game(n, cfg, seed=seed, keep_log=False)
    play_game(s, [RandomBot() for _ in range(n)], rng)
    return s


@pytest.mark.parametrize("variant", [
    dict(turn_order="score"), dict(turn_order="score_final"), dict(turn_pattern="snake"),
    dict(turn_structure="hold"), dict(turn_structure="hold", turn_order="score"),
])
def test_variants_complete_and_conserve(variant):
    cfg = replace(GameConfig(), **variant)
    for g in range(10):
        s = _play_out(cfg, n=2 + g % 4, seed=g)
        assert s.game_over and not s.track_cards()
        for i in range(s.num_players):
            assert cubes_of(s, i) == cfg.cube_cap


def test_snake_order():
    s = new_game(3, replace(GameConfig(), turn_pattern="snake"), seed=0)
    seen = []
    for _ in range(6):
        seen.append(s.current)
        step(s, Action("draw") if len(s.players[s.current].hand) < 7 else legal_actions(s)[0])
    assert seen == [0, 1, 2, 2, 1, 0]


def test_score_order_puts_leader_first():
    cfg = replace(GameConfig(), turn_order="score", turns_per_round=1)
    s = new_game(3, cfg, seed=0)
    s.players[2].vp = 10
    s.players[0].vp = 5
    for _ in range(3):
        step(s, Action("draw"))
    assert s.order == [2, 0, 1]


def test_hold_round_ends_when_all_pass_and_reopens_after_action():
    cfg = replace(GameConfig(), turn_structure="hold", turns_per_round=2)
    s = new_game(3, cfg, seed=0)
    step(s, Action("pass"))          # A passes
    step(s, Action("draw"))          # B acts -> A may act again
    step(s, Action("pass"))          # C passes
    assert s.current == 0 and s.round == 1
    step(s, Action("pass"))          # A passes
    step(s, Action("pass"))          # B passes (still has a token)
    assert s.round == 2              # everyone passed since B's action


@pytest.mark.parametrize("variant", [
    dict(cpu_cycle="turn", pipeline_depth=3), dict(cpu_cycle="turn", pipeline_depth=5, lock_echo_slot=True),
    dict(cpu_cycle="turn", final_cascade=False), dict(cpu_cycle="turn", turn_order="score"),
])
def test_turn_cpu_completes_and_conserves(variant):
    cfg = replace(GameConfig(), **variant)
    for g in range(10):
        s = _play_out(cfg, n=2 + g % 4, seed=g)
        assert s.game_over
        for i in range(s.num_players):
            assert cubes_of(s, i) == cfg.cube_cap
        assert total_cards(s) == len(s.table)


def test_turn_cpu_executes_front_card_each_turn():
    cfg = replace(GameConfig(), cpu_cycle="turn", pipeline_depth=2)
    s = new_game(2, cfg, seed=0)
    first, second = [c for c in s.deck if s.table[c].kind == "plain"][:2]
    s.deck.remove(first); s.deck.remove(second)
    s.players[0].hand.append(first)
    s.players[1].hand.append(second)
    step(s, Action("play", first))                # stack: [first] (below depth)
    assert [tc.card for tc in s.slots[0]] == [first]
    step(s, Action("play", second))               # stack reaches depth 2 -> front executes
    assert [tc.card for tc in s.slots[0]] == [second]
    assert s.stats.echoes == 1


# ---- Race Condition payload ----------------------------------------------

from echoes.config import race_condition  # noqa: E402
from echoes.state import Sheet  # noqa: E402


def test_race_games_complete_and_conserve():
    for g in range(12):
        n = 2 + g % 4
        cfg = race_condition()
        s = _play_out(cfg, n=n, seed=g)
        assert s.game_over and not s.decisions and not s.ending
        assert total_cards(s) == len(s.table)
        for i in range(n):
            assert cubes_of(s, i) == cfg.cube_cap


def test_capture_waits_for_execute_or_bank():
    cfg = race_condition(pipeline_depth=1, turn_order="rotate")
    s = new_game(2, cfg, seed=0)
    card = next(c for c in s.deck if s.table[c].kind == "plain")
    s.deck.remove(card)
    s.players[0].hand.append(card)
    step(s, Action("play", card))           # depth 1: executes at once, A holds the lock
    assert s.decisions == [(0, card)]
    assert s.current == 0                    # A must decide before B plays
    assert {a.kind for a in legal_actions(s)} == {"execute", "bank"}
    vp = s.players[0].vp
    step(s, Action("bank", card))
    assert s.players[0].vp == vp + bin(s.data[card]).count("1")
    assert s.current == 1


def test_execute_flips_register_and_completes_sheet():
    cfg = race_condition(pipeline_depth=1, turn_order="rotate")
    s = new_game(2, cfg, seed=0)
    card = next(c for c in s.deck if s.table[c].kind == "plain")
    s.deck.remove(card)
    s.players[0].hand.append(card)
    s.registers[0] = 0
    s.sheets[0] = Sheet(0, s.data[card], 9)  # this card's data is exactly the missing bits
    vp = s.players[0].vp
    step(s, Action("play", card))
    step(s, Action("execute", card))
    assert s.players[0].vp == vp + 9 + s.table[card].now.vp
    assert s.stats.sheets == 1
    assert s.sheets[0] is not None and s.registers[0] == s.sheets[0].inp   # next sheet loaded


def test_determinize_hides_opponent_sheet_outputs_only():
    s = new_game(4, race_condition(), seed=2)
    d = s.determinize(0, random.Random(1))
    assert d.sheets[0] == s.sheets[0]
    assert d.registers == s.registers
    assert all(d.sheets[i].inp == s.sheets[i].inp for i in range(1, 4))


def test_tie_break_rules():
    from echoes.engine import winners
    s = new_game(3, race_condition(), seed=1)
    for p, (vp, prog, sup) in zip(s.players, [(10, 1, 4), (10, 2, 1), (10, 2, 1)]):
        p.vp, p.programs, p.supply = vp, prog, sup
    assert winners(s, "none") == [0, 1, 2]
    assert winners(s, "supply") == [0]
    assert winners(s, "programs") == [1, 2]
    s.players[2].supply = 3
    assert winners(s) == [2]          # race preset breaks ties on programs, then supply
    s.players[0].vp = 11
    assert winners(s, "programs") == [0]   # VP always comes first


def test_programs_counted_on_completion():
    import random
    from echoes.bots import make_bot, play_game
    for seed in range(5):
        s = new_game(3, race_condition(), seed=seed)
        play_game(s, [make_bot("greedy") for _ in range(3)], random.Random(seed))
        assert sum(p.programs for p in s.players) == s.stats.sheets
