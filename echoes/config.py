"""Tunable rules. Every open design question should be a switch here so the
simulator can compare variants instead of us arguing about them."""

from __future__ import annotations

from dataclasses import dataclass, field

from .cards import DEFAULT_DECK, RACE_DECK, CardType


TIE_BREAKS = ("none", "supply", "programs")

# Bump when a rule of the Race Condition preset changes, so playtest stats can be split by rules.
# 1.0: programs dealt from all 160 (input, output) pairs.
# 1.1: programs dealt from the 40 printed program cards (4 Dec 2026).
RULES_VERSION = "1.1"


@dataclass(frozen=True)
class GameConfig:
    rounds: int = 6
    turns_per_round: int = 2          # turns each player takes per round
    track_length: int = 2             # slots after Incoming; a card echoes L rounds after it enters
    hand_size: int = 5                # dealt at start
    draw_count: int = 2               # cards gained by the Draw action
    hand_limit: int = 7
    start_cubes: int = 5              # cubes in supply at start
    cube_cap: int = 10                # cubes in each player's colour (physical limit)
    commit_cubes: int = 2             # cubes placed by the Commit action
    rally_cubes: int = 2              # cubes placed by a Rally card
    sabotage_strength: int = 2        # opposing cubes removed by Sabotage
    auto_stake: bool = True           # playing a card puts one of your cubes on it
    echo_to_owner: bool = False       # True = "pure A": echoes always pay the player who played the card
    tie_rule: str = "owner_then_fizzle"  # or "owner_then_seat"
    tie_break: str = "supply"   # final ranking after VP: "supply", "programs" (then supply) or "none"
    final_cascade: bool = True        # after the last round, everything left on the track echoes
    lock_echo_slot: bool = False      # no cubes may be added to/removed from cards in the echo slot
    # --- turn-order variants (the "last word" workshop) ---
    turn_order: str = "rotate"        # "rotate" | "score" (leader acts first, trailer last) | "score_final"
    turn_pattern: str = "cycle"       # "cycle" A B C D A B C D | "snake" A B C D D C B A
    turn_structure: str = "fixed"     # "fixed" turns | "hold": spend action tokens or pass; round ends
                                      #   when everyone with tokens has passed since the last action
    # --- CPU cycle (Race Condition experiment) ---
    cpu_cycle: str = "round"          # "round": track shifts at round end | "turn": the program stack is one
                                      #   queue and its front card executes at the end of EVERY player turn
    pipeline_depth: int = 4           # turn mode: the front card only executes while the stack holds >= this many
                                      # (in turn mode, lock_echo_slot freezes locks on the front card)
    # --- Race Condition payload: registers and secret program sheets ---
    payload: bool = False             # captured data: execute (flip register bits) or bank (score pips)
    sheet_distances: tuple[int, ...] = (2, 3)  # bits between a sheet's INPUT and OUTPUT
    sheet_bonus_per_bit: int = 3      # sheet bonus = this x distance
    sheet_deck: str = "all"           # "all": every (input, output) pair at those distances;
                                      # "printed": the 40 program cards (cards.PROGRAM_DECK) at those distances
    deck: tuple[CardType, ...] = field(default=DEFAULT_DECK)

    def __post_init__(self) -> None:
        if self.tie_rule not in ("owner_then_fizzle", "owner_then_seat"):
            raise ValueError(f"unknown tie_rule {self.tie_rule!r}")
        if self.tie_break not in TIE_BREAKS:
            raise ValueError(f"unknown tie_break {self.tie_break!r}")
        if self.turn_order not in ("rotate", "score", "score_final"):
            raise ValueError(f"unknown turn_order {self.turn_order!r}")
        if self.turn_pattern not in ("cycle", "snake"):
            raise ValueError(f"unknown turn_pattern {self.turn_pattern!r}")
        if self.turn_structure not in ("fixed", "hold"):
            raise ValueError(f"unknown turn_structure {self.turn_structure!r}")
        if self.sheet_deck not in ("all", "printed"):
            raise ValueError(f"unknown sheet_deck {self.sheet_deck!r}")
        if self.cpu_cycle not in ("round", "turn"):
            raise ValueError(f"unknown cpu_cycle {self.cpu_cycle!r}")
        if self.track_length < 1:
            raise ValueError("track_length must be >= 1")


def race_condition(**overrides) -> GameConfig:
    """The Race Condition preset: per-turn CPU, front card frozen, scheduler turn
    order, registers and program sheets."""
    base = dict(deck=RACE_DECK, payload=True, cpu_cycle="turn", pipeline_depth=6,
                lock_echo_slot=True, turn_order="score",
                sheet_distances=(1, 2), sheet_bonus_per_bit=4, sheet_deck="printed",
                tie_break="programs")
    base.update(overrides)
    return GameConfig(**base)
