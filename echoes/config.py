"""Tunable rules. Every open design question should be a switch here so the
simulator can compare variants instead of us arguing about them."""

from __future__ import annotations

from dataclasses import dataclass, field

from .cards import DEFAULT_DECK, CardType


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
    final_cascade: bool = True        # after the last round, everything left on the track echoes
    lock_echo_slot: bool = False      # no cubes may be added to/removed from cards in the echo slot
    deck: tuple[CardType, ...] = field(default=DEFAULT_DECK)

    def __post_init__(self) -> None:
        if self.tie_rule not in ("owner_then_fizzle", "owner_then_seat"):
            raise ValueError(f"unknown tie_rule {self.tie_rule!r}")
        if self.track_length < 1:
            raise ValueError("track_length must be >= 1")
