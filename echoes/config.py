"""Tunable rules. Every open design question should be a switch here so the
simulator can compare variants instead of us arguing about them."""

from __future__ import annotations

from dataclasses import dataclass, field

from .cards import DEFAULT_DECK, RACE_DECK, STACK_DECK, CardType


TIE_BREAKS = ("none", "supply", "programs", "finish")

# Bump when a rule of the Race Condition preset changes, so playtest stats can be split by rules.
# 1.0: programs dealt from all 160 (input, output) pairs.
# 1.1: programs dealt from the 40 printed program cards (4 Dec 2026).
RULES_VERSION = "1.1"
STACK_VERSION = "2.0"

# Modules a game can switch on: name -> one-line description. An expansion adds its name
# here and puts its rules behind `"name" in config.modules` (or MODULE_SETTINGS below).
# Games then record their edition, e.g. "1.1+secret-locks", so playtest stats for base games
# and for each mix of modules stay apart (see docs/EXPANSIONS.md).
KNOWN_MODULES: dict[str, str] = {
    "lock-and-load": "Lock and load: when you load a card or fetch, also place 1 lock.",
    "secret-locks": "Secret locks: no place-locks turn; each round starts with every player "
                    "placing up to 3 locks in secret, revealed together.",
}
# Settings a module switches on (the Dec 2026 strategy experiments that became options;
# see docs/STRATEGY_EXPERIMENTS.md). Mirrored in web/engine.js MODULE_SETTINGS.
MODULE_SETTINGS: dict[str, dict] = {
    "lock-and-load": {"bonus_lock": "any"},
    "secret-locks": {"secret_locks": 3},
}


def edition(rules: str, modules: tuple[str, ...] | list[str] = ()) -> str:
    """The rules version plus the modules in play, in a fixed order: "1.1", "1.1+events"."""
    return "+".join([rules, *sorted(modules)])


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
    tie_break: str = "supply"   # "supply", "programs" (then supply), "finish" (programs then rounds) or "none"
    final_cascade: bool = True        # after the last round, everything left on the track echoes
    lock_echo_slot: bool = False      # no cubes may be added to/removed from cards in the echo slot
    # --- turn-order variants (the "last word" workshop) ---
    turn_order: str = "rotate"        # "rotate" | "score" (leader acts first, trailer last) | "score_final"
    turn_pattern: str = "cycle"       # "cycle" A B C D A B C D | "snake" A B C D D C B A
    turn_structure: str = "fixed"     # "fixed" turns | "hold": spend action tokens or pass; round ends
                                      #   when everyone with tokens has passed since the last action
    # --- CPU cycle (Race Condition experiment) ---
    cpu_cycle: str = "round"          # "round": track shifts at round end | "turn": the program stack is one
                                      #   queue executed every turn | "stack": load, patch, execute LIFO, decide
    pipeline_depth: int = 4           # turn mode: the front card only executes while the stack holds >= this many
                                      # (in turn mode, lock_echo_slot freezes locks on the front card)
    # --- Race Condition payload: registers and secret program sheets ---
    payload: bool = False             # captured data: execute (flip register bits) or bank (score pips)
    sheet_distances: tuple[int, ...] = (2, 3)  # bits between a sheet's INPUT and OUTPUT
    sheet_bonus_per_bit: int = 3      # sheet bonus = this x distance
    register_bits: int = 4            # bits in each virus's register (values 0 .. 2**bits - 1)
    modules: tuple[str, ...] = ()     # expansion modules switched on (see KNOWN_MODULES)
    # --- Dec 2026 "more strategy" experiments. bonus_lock and secret_locks are also in
    #     web/engine.js (as the lock-and-load and secret-locks modules); the rest are Python only.
    bonus_lock: str = "off"           # "any": a load or fetch also places 1 lock; "fetch": only a fetch does
    fetch_swap: bool = False          # a fetch may also swap your program for a new one
    programs_held: int = 1            # programs in hand; complete any; with 2+ the register is not reset
    hijack_consolation: int = 0       # VP a card's owner scores when someone else captures it
    secret_locks: int = 0             # >0: no place-locks turn; each round starts with every player
                                      #   placing up to this many locks in secret (revealed together)
    sheet_deck: str = "all"           # "all": every (input, output) pair at those distances;
                                      # "printed": the 40 program cards (cards.PROGRAM_DECK) at those distances
    deck: tuple[CardType, ...] = field(default=DEFAULT_DECK)

    def __post_init__(self) -> None:
        for m in self.modules:                        # a module's settings win over the fields
            for k, v in MODULE_SETTINGS.get(m, {}).items():
                object.__setattr__(self, k, v)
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
        if self.cpu_cycle not in ("round", "turn", "stack"):
            raise ValueError(f"unknown cpu_cycle {self.cpu_cycle!r}")
        if self.cpu_cycle == "stack":
            if self.modules or self.secret_locks or self.bonus_lock != "off" or self.start_cubes or self.cube_cap:
                raise ValueError("v2 does not use locks or modules")
            if (not self.payload or self.deck != STACK_DECK or self.turns_per_round != 2
                    or self.turn_structure != "fixed" or self.turn_pattern != "cycle"
                    or self.hand_size != 5 or self.hand_limit < 5 or self.programs_held != 1):
                raise ValueError("use the Race Condition v2 preset")
        if self.track_length < 1:
            raise ValueError("track_length must be >= 1")
        if not 2 <= self.register_bits <= 8:
            raise ValueError("register_bits must be 2 to 8")
        if self.sheet_deck == "printed" and self.register_bits != 4:
            raise ValueError('the printed program deck is for 4-bit registers; use sheet_deck="all"')
        if self.bonus_lock not in ("off", "any", "fetch"):
            raise ValueError(f"unknown bonus_lock {self.bonus_lock!r}")
        if not 1 <= self.programs_held <= 3:
            raise ValueError("programs_held must be 1 to 3")
        if self.hijack_consolation < 0 or not 0 <= self.secret_locks <= 4:
            raise ValueError("hijack_consolation must be >= 0 and secret_locks 0 to 4")
        unknown = [m for m in self.modules if m not in KNOWN_MODULES]
        if unknown:
            raise ValueError(f"unknown module(s): {', '.join(map(str, unknown))}")
        if len(set(self.modules)) != len(self.modules):
            raise ValueError("a module is listed twice")
        top = 1 << self.register_bits
        if any(d >= top for ct in self.deck for d in ct.data):
            raise ValueError(f"card data must fit in {self.register_bits} bits")


def race_condition(**overrides) -> GameConfig:
    """The Race Condition preset: per-turn CPU, front card frozen, scheduler turn
    order, registers and program sheets."""
    base = dict(deck=RACE_DECK, payload=True, cpu_cycle="turn", pipeline_depth=6,
                lock_echo_slot=True, turn_order="score",
                sheet_distances=(1, 2), sheet_bonus_per_bit=4, sheet_deck="printed",
                tie_break="programs")
    base.update(overrides)
    return GameConfig(**base)


def race_v2(**overrides) -> GameConfig:
    """Memory, a shared last-in-first-out code stack and program-only scoring."""
    base = dict(deck=STACK_DECK, cpu_cycle="stack", auto_stake=False, start_cubes=0, cube_cap=0,
                lock_echo_slot=False, final_cascade=False, tie_break="finish")
    base.update(overrides)
    return race_condition(**base)
