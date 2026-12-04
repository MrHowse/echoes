"""Print-and-play kit: the printed game matches the engine, and the duplex layout lines up."""

import re
from collections import Counter

import pytest

from echoes.cards import RACE_DECK
from echoes.config import race_condition
from echoes.state import make_sheets, new_game
from echoes.webtheme import WEB
from echoes.pnp import (CARD_H, CARD_W, CARD_TEXT, PAPER, PROGRAM_DECK, BONUS_PER_BIT, Item, bits,
                        boards_document, card_sheets, cards_document, instruction_cards, mirror_x,
                        rules_document, token_sheet)


def test_rules_text_matches_the_engine_preset():
    """The printed rules state these numbers in prose; change them together."""
    c = race_condition()
    assert (c.rounds, c.turns_per_round, c.hand_size, c.hand_limit, c.draw_count) == (6, 2, 5, 7, 2)
    assert (c.start_cubes, c.cube_cap, c.commit_cubes, c.rally_cubes, c.sabotage_strength) == (5, 10, 2, 2, 2)
    assert (c.pipeline_depth, c.cpu_cycle, c.lock_echo_slot, c.auto_stake, c.final_cascade) == (6, "turn", True, True, True)
    assert (c.tie_rule, c.tie_break, c.turn_order) == ("owner_then_fizzle", "programs", "score")
    assert c.sheet_distances == (1, 2) and c.sheet_bonus_per_bit == BONUS_PER_BIT


def test_instruction_cards_are_the_engine_deck():
    cards = instruction_cards()
    assert len(cards) == sum(ct.count for ct in RACE_DECK) == 44
    for ct in RACE_DECK:
        assert [c.data for c in cards if c.name == ct.name] == list(ct.data)
    assert set(CARD_TEXT) == {ct.name for ct in RACE_DECK}


def test_program_deck_is_balanced():
    assert len(set(PROGRAM_DECK)) == 40
    one = [(a, b) for a, b in PROGRAM_DECK if bits(a ^ b) == 1]
    two = [(a, b) for a, b in PROGRAM_DECK if bits(a ^ b) == 2]
    assert len(one) == 16 and len(two) == 24                     # same 2:3 mix as the engine's 160
    assert sorted(a for a, _ in one) == list(range(16))          # one-bit: every input once
    assert sorted(b for _, b in one) == list(range(16))          # ... and every output once
    assert Counter(a ^ b for a, b in one) == {1: 4, 2: 4, 4: 4, 8: 4}
    assert set(Counter(a ^ b for a, b in two).values()) == {4}   # each pair of tiles 4 times
    for side in (0, 1):
        counts = Counter(p[side] for p in PROGRAM_DECK)
        assert len(counts) == 16 and set(counts.values()) <= {2, 3}


@pytest.mark.parametrize("paper", PAPER)
def test_cards_fit_the_page_and_backs_mirror(paper):
    pw, ph = PAPER[paper]
    sheets = card_sheets(paper)
    assert len(sheets) == 10                                     # 5 instruction + 5 program sheets
    for items in sheets:
        assert len(items) == 9
        for it in items:
            assert (it.w, it.h) == (CARD_W, CARD_H)
            assert it.x >= 5 and it.y >= 5 and it.x + it.w <= pw - 5 and it.y + it.h <= ph - 5
            bx = mirror_x(paper, it)
            assert bx >= 5 and bx + it.w <= pw - 5
            assert abs((pw - (bx + it.w)) - it.x) < 1e-9         # same distance from the opposite edge
    tok, _ = token_sheet(paper)
    for it in tok:
        assert it.x >= 5 and it.x + it.w <= pw - 5 and it.y >= 5 and it.y + it.h <= ph - 5
    assert sum(1 for it in tok if '"tile on"' in it.front and '"tile"' in (it.back or "")) == 24


def test_a_back_lands_behind_its_front():
    it = Item(10, 20, CARD_W, CARD_H, "f", "b")
    assert mirror_x("a4", it) == 210 - 10 - CARD_W


@pytest.mark.parametrize("paper", PAPER)
def test_documents_build(paper):
    cards = cards_document(paper)
    pages = cards.count('<section class="page')
    assert pages == 24 and pages % 2 == 0                        # every front has a back page
    for c in instruction_cards():
        assert f"// core {c.number:02d}/44" in cards
    for i in range(1, 41):
        assert f"// core P{i:02d}/40" in cards
    for doc in (cards, boards_document(paper), rules_document(paper)):
        assert "data:font/woff2;base64," in doc and 'data-skin="github-light"' in doc
        assert f"size:{PAPER[paper][0]}mm {PAPER[paper][1]}mm" in doc
    rules = rules_document(paper)
    for ct in RACE_DECK:
        assert f">{ct.name}<" in rules
    assert not re.search(r"\{[a-z_]+\}", rules)                  # no unfilled template fields


def test_digital_game_deals_the_printed_programs():
    s = new_game(4, race_condition(), seed=3)
    dealt = [(sh.inp, sh.out) for sh in s.sheets] + [(sh.inp, sh.out) for sh in s.sheet_deck]
    assert sorted(dealt) == sorted(PROGRAM_DECK)
    assert all(sh.bonus == BONUS_PER_BIT * bits(sh.inp ^ sh.out) for sh in s.sheet_deck)
    assert len(make_sheets(race_condition(sheet_deck="all"))) == 160
    assert len(make_sheets(race_condition(sheet_distances=(2, 3)))) == 24      # printed two-bit cards only
    with pytest.raises(ValueError):
        make_sheets(race_condition(sheet_distances=(3,)))
    with pytest.raises(ValueError):
        race_condition(sheet_deck="nope")


def test_js_engine_carries_the_same_program_deck():
    js = (WEB / "engine.js").read_text()
    body = js.split("const PROGRAM_DECK = [", 1)[1].split("];", 1)[0]
    assert [tuple(map(int, p)) for p in re.findall(r"\[(\d+), (\d+)\]", body)] == list(PROGRAM_DECK)


def test_rulebook_explains_the_optional_rules():
    """The printed optional rules state the module numbers in prose; change them together."""
    from echoes.config import KNOWN_MODULES
    from echoes.pages import GAME_OPTIONS
    rules = rules_document("a4")
    assert "# optional rules" in rules
    for m in GAME_OPTIONS:
        assert m in KNOWN_MODULES and f"<h3>{m}</h3>" in rules
    assert race_condition(modules=("secret-locks",)).secret_locks == 3 and "up to 3 locks" in rules
    assert race_condition(modules=("lock-and-load",)).bonus_lock == "any" and "<b>1 lock</b>" in rules
