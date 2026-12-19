"""Card definitions for Contested Echoes (v0 placeholder cards).

Every card has two halves:
  * a small *now* effect that happens immediately, only for the player who plays it;
  * a bigger *echo* effect that happens when the card falls off the end of the
    Echo Track, for whoever has the most influence (cubes) on it.

Cards are data, so balance changes are edits to DEFAULT_DECK, not to the engine.
Numbers here are first guesses for the bots to break, not tuned values.
"""

from __future__ import annotations

from dataclasses import dataclass

# What a card's "now" half does, beyond any VP/cube/draw gain.
#   plain    - nothing extra
#   rally    - place up to 2 cubes from your supply on cards (immediately)
#   delay    - at round end, move the target one slot further from the echo end
#   rush     - at round end, move the target one slot closer to the echo end
#   swap     - at round end, two target cards exchange places
#   sabotage - at round end, remove up to 2 opposing cubes from the target
KINDS = ("plain", "rally", "delay", "rush", "swap", "sabotage")
MANIPULATIONS = ("delay", "rush", "swap", "sabotage")
TARGETS_NEEDED = {"delay": 1, "rush": 1, "sabotage": 1, "swap": 2}


@dataclass(frozen=True)
class Effect:
    vp: int = 0
    cubes: int = 0
    draw: int = 0

    def describe(self) -> str:
        parts = []
        if self.vp:
            parts.append(f"+{self.vp} VP")
        if self.cubes:
            parts.append(f"+{self.cubes} cube{'s' if self.cubes > 1 else ''}")
        if self.draw:
            parts.append(f"draw {self.draw}")
        return ", ".join(parts) or "-"


@dataclass(frozen=True)
class CardType:
    name: str
    kind: str
    now: Effect
    echo: Effect
    count: int
    # Race Condition: one 4-bit data pattern per copy (bits 8 4 2 1). Empty = no data.
    data: tuple[int, ...] = ()

    def describe(self) -> str:
        extra = {
            "plain": "",
            "rally": "place up to 2 cubes on any cards; ",
            "delay": "round end: target moves 1 slot away from the echo end; ",
            "rush": "round end: target moves 1 slot toward the echo end; ",
            "swap": "round end: two targets swap places; ",
            "sabotage": "round end: remove 2 opposing cubes from target; ",
        }[self.kind]
        return f"{self.name}: NOW {extra}{self.now.describe()} | ECHO {self.echo.describe()}"


DEFAULT_DECK: tuple[CardType, ...] = (
    CardType("Harvest", "plain", Effect(vp=1), Effect(vp=3), 8),
    CardType("Windfall", "plain", Effect(), Effect(vp=6), 4),
    CardType("Recruit", "plain", Effect(cubes=1), Effect(vp=1, cubes=2), 6),
    CardType("Scout", "plain", Effect(draw=1), Effect(vp=1, draw=2), 6),
    CardType("Rally", "rally", Effect(), Effect(vp=2), 5),
    CardType("Delay", "delay", Effect(), Effect(vp=2), 4),
    CardType("Rush", "rush", Effect(), Effect(vp=2), 4),
    CardType("Swap", "swap", Effect(), Effect(vp=2), 3),
    CardType("Sabotage", "sabotage", Effect(), Effect(vp=2), 4),
)


# Race Condition deck: instruction on top (NOW), 4-bit data on the bottom.
# ECHO effects are empty: what executes is the data, captured by the lock holder.
# Mostly single-bit data so most cards fix exactly one bit; DATA cards are 3-bit plums.
RACE_DECK: tuple[CardType, ...] = (
    CardType("ADD", "plain", Effect(vp=1), Effect(), 8, (1, 2, 4, 8, 1, 2, 4, 8)),
    CardType("FORK", "plain", Effect(cubes=1), Effect(), 6, (1, 2, 4, 8, 3, 12)),
    CardType("FETCH", "plain", Effect(draw=1), Effect(), 6, (8, 4, 2, 1, 5, 10)),
    CardType("LOCK", "rally", Effect(), Effect(), 5, (1, 2, 4, 8, 6)),
    CardType("NOP", "delay", Effect(), Effect(), 4, (1, 2, 4, 8)),
    CardType("JMP", "rush", Effect(), Effect(), 4, (8, 4, 2, 1)),
    CardType("XCHG", "swap", Effect(), Effect(), 3, (9, 6, 3)),
    CardType("KILL", "sabotage", Effect(), Effect(), 4, (1, 2, 4, 8)),
    CardType("DATA", "plain", Effect(), Effect(), 4, (7, 11, 13, 14)),
)


# V2: every card can supply data or an XOR mask. Its printed opcode is a second
# way to play it. Preserve v1's distribution of 32 singles, 8 pairs and 4 triples.
STACK_DECK = (
    CardType("XCHG", "plain", Effect(), Effect(), 22, (1, 2, 4, 8) * 4 + (3, 6, 9, 12, 7, 14)),
    CardType("MOV", "plain", Effect(), Effect(), 22, (1, 2, 4, 8) * 4 + (3, 5, 6, 10, 11, 13)),
)


# 40 program cards. The engine deals from all 160 (input, output) pairs one or two bits
# apart; a printed deck keeps the same 2:3 mix of one-bit and two-bit programs:
# - 16 one-bit programs: every input once, every output once, each tile flipped 4 times.
# - 24 two-bit programs: each of the 6 pairs of tiles flipped 4 times.
# Over all 40, every value 0-F is an input 2 or 3 times and an output 2 or 3 times.
# Simulated with greedy bots (600 games per player count) against the full 160: same
# mean score and programs per player within noise. The Race Condition preset deals from these
# (config.sheet_deck = "printed"), so the digital and printed games match. See docs/RACE_CONDITION.md.
PROGRAM_DECK: tuple[tuple[int, int], ...] = (
    (0, 8), (1, 5), (2, 10), (3, 7), (4, 6), (5, 1), (6, 4), (7, 3),
    (8, 0), (9, 11), (10, 2), (11, 9), (12, 13), (13, 12), (14, 15), (15, 14),
    (0, 12), (1, 2), (1, 7), (2, 4), (2, 11), (3, 5), (3, 15), (4, 1),
    (5, 0), (5, 3), (6, 12), (7, 13), (7, 14), (8, 2), (9, 0), (9, 3),
    (10, 6), (10, 9), (11, 8), (12, 9), (13, 1), (13, 4), (14, 13), (15, 10),
)


def build_card_table(deck: tuple[CardType, ...]) -> list[CardType]:
    """Expand a deck spec into a list indexed by physical card id."""
    table: list[CardType] = []
    for ct in deck:
        if ct.kind not in KINDS:
            raise ValueError(f"unknown card kind {ct.kind!r}")
        if ct.data and len(ct.data) != ct.count:
            raise ValueError(f"{ct.name}: needs one data pattern per copy")
        table.extend([ct] * ct.count)
    return table


def build_data(deck: tuple[CardType, ...]) -> list[int]:
    """Data pattern per physical card id (0 = none)."""
    out: list[int] = []
    for ct in deck:
        out.extend(ct.data if ct.data else (0,) * ct.count)
    return out


def bits(x: int) -> int:
    return bin(x).count("1")


def hexbits(x: int) -> str:
    return f"{x:X}({x:04b})"
