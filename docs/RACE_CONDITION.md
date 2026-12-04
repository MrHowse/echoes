# Race Condition — design v1 (draft for decision)

Theme reskin of Contested Echoes, from the user's "CPU Viruses" concept (4 Dec 2026).
Commercial hobby game first; teaching computational thinking is a bonus, never a tax.

## One-line pitch
Rival viruses race to hijack a CPU: load instructions into a shared program stack,
lock the data you need, and make it execute on your terms.

## Theme map (engine term -> table term)
| Engine | Race Condition | Physical |
|---|---|---|
| Track | **Program stack**, front card = next to execute | Row of cards, CPU board at the front |
| Echo | **Execute**: the front card runs once per player turn | Card leaves the stack |
| Cubes | **Locks** (threads) | Cubes in virus colours |
| Claimant | **Lock holder**: most locks captures the data | |
| Delay / Rush / Swap / Sabotage | `NOP` / `JMP` / `XCHG` / `KILL` | Instruction half of a card |
| Rally | `LOCK` (place 2 locks) | |
| Draw | `FETCH` | |
| Score order | **Scheduler**: the process with the least progress acts last ("aging" prevents starvation) | Read off the score track |

## Card anatomy (two halves, as now)
- **Instruction** (top): what happens when you load the card. Small, immediate, yours.
- **Data** (bottom): a 4-bit pattern, i.e. one hex digit, drawn as four pips (8 4 2 1)
  with the hex value printed beside it. This is what the lock holder captures.

## Virus board and program sheets (the secret payload)
- Each virus has a **register**: four two-sided bit tiles (8 4 2 1), hex value printed
  under each combination. Public. It starts at the input printed on your first sheet.
- You hold one secret **program sheet**: `INPUT 0x3 -> OUTPUT 0xA` (0011 -> 1010).
- When you capture a data card, choose:
  - **Execute it**: flip your register's tiles wherever the card has a lit pip (XOR,
    without saying XOR). Keep the card face down in your heap.
  - **Bank it**: score points equal to its pips.
- When your register equals your sheet's output: reveal the sheet, score its bonus,
  draw a new sheet and **reset your register to its INPUT** (user decision, 3 Dec 2026:
  keeps every sheet a true input -> output program with a known distance).
- Sheets need 1 or 2 bits flipped; bonus = 4 VP per bit (4 or 8). See tuning below.
- Final score = banked points + completed sheet bonuses. Most points wins.

Why this shape:
- It is the user's "take a particular input and turn it into a certain output".
- Registers are public, targets secret: you can see where everyone *is*, not where
  they are *going*. Light deduction, not Cluedo.
- Flipping lit tiles needs no arithmetic. Hex and binary are on the cards for
  those who want to learn them.
- Quick maths (mostly single-pip deck): about 2 executed cards finish a sheet,
  about half of all cards help any given player at the start, so roughly 2 sheets
  per player per game at 4p. To be confirmed by simulation.

## CPU cycle (user decision: the front card executes every player turn)
At the end of each turn, pending instructions resolve, then if the stack holds at
least *pipeline depth* cards, the front card executes and its lock holder captures it.

Simulation (4 Dec 2026, Monte Carlo bots in every seat, 100 games per cell, scheduler
turn order). "Self" = share of executions captured by the player whose turn fired
them; a fair share is 25% at 4p and 33% at 3p. Chance alone gives a skew of ~6.

| Variant | 4p skew | 4p self | 3p skew | 3p self | Ties 4p/3p |
|---|---|---|---|---|---|
| Round-based (current) | 6.8 | n/a | 9.8 | n/a | 15 / 15 |
| Per turn, depth 3 | 10.5 | 29% | 2.0 | 43% | 23 / 17 |
| Per turn, depth 5 | 7.2 | 31% | 5.7 | 39% | 23 / 16 |
| Per turn, depth 5, front frozen | 4.5 | 24% | 3.7 | 31% | 22 / 23 |
| Per turn, depth 7, front frozen | 2.0 | 25% | 5.7 | 28% | 28 / 8 |

Reading: per-turn execution works if locks freeze on the front card. The active
player then captures no more than a fair share, and seat skew is within chance at
both counts. Without freezing, the active player has an edge at 3p (39-43%).
Ties for first stay high (8-28%); the payload scoring needs to fix that.
Recommended: per-turn CPU, front card frozen, depth 5-7 (settle with more games).

## Program sheet tuning (3 Dec 2026)
Monte Carlo bots (`mcfast`) in every seat, 100 games per cell, preset as below.
"sh/p" = programs completed per player per game. Target was about 1.5-2.

| Variant | 3p sh/p | 3p skew | 3p ties | 4p sh/p | 4p skew | 4p ties |
|---|---|---|---|---|---|---|
| 2-3 bits, 3 VP/bit (v1 build) | 1.3 | 2.8 | 12% | 1.3 | 7.0 | 13% |
| 2-3 bits, 4 VP/bit | 1.3 | 2.8 | 11% | 1.4 | 5.0 | 5% |
| 2-3 bits, 5 VP/bit | 1.4 | 5.2 | 5% | 1.4 | 5.5 | 8% |
| 2-3 bits, depth 5 | 1.2 | 11.3 | 11% | 1.3 | 3.0 | 18% |
| 1-2 bits, 3 VP/bit | 1.5 | 3.8 | 15% | 1.6 | 4.0 | 11% |
| **1-2 bits, 4 VP/bit (new default)** | **1.7** | 8.3 | 6% | **1.9** | 5.5 | 16% |

Reading:
- Only the easier sheets (1-2 bits) reach the target. They are the new default, at
  4 VP per bit (a sheet is worth 4 or 8).
- Seat skew is within chance everywhere except depth 5 at 3p (11.3) and, borderline,
  the new default at 3p (8.3). With 100 games the 90th percentile from chance alone is
  about 9, so this needs a re-run with more games before we trust or reject it.
  **Re-run, 1,000 games at 3p (3 Dec 2026): seats win 34 / 34 / 32%, skew 1.0, ties
  8.6%, 1.7 programs per player, active player captures 31.6%. Seat balance is fine;
  the earlier 8.3 was noise.**
- Ties for first bounce between 5% and 18% with no clear pattern. At 100 games the
  noise on a tie rate is roughly +/-3-4 points, so no variant has clearly fixed ties.
- The active player captures a fair share (25% at 4p, 30-33% at 3p).

Action mix (greedy bots, 30 games at 4p): of 48 turns per game, about 19 load a card,
26 place locks and 2 fetch. So only about 19 cards execute per game, about 5 per
player. Placing locks is the dominant action. Watch whether human players find that
dull; levers if so: cheaper loading (load + 1 free lock), fewer locks per placement,
or a smaller lock supply.

## Tie-breaker (3 Dec 2026)
Rule: after VP, most programs completed wins, then most locks left in supply; anyone
still level shares the win. `tie_break="programs"` in the preset. Bots ignore the
tie-breaker, so every rule is measured on the same games (Monte Carlo bots, 1,000
games per player count).

| Players | Top two level on VP | Shared win, no tie-breaker | Locks left only | Programs, then locks |
|---|---|---|---|---|
| 3 | 8.6% | 8.6% | 3.6% | **1.4%** |
| 4 | 13.4% | 13.4% | 5.5% | **2.7%** |

Seat win rates with the new rule: 3p 34 / 34 / 32 (skew 1.2), 4p 28 / 26 / 23 / 23
(skew 3.2, close to the edge of chance at this sample size; seat A is not always first
because the scheduler sets turn order by score).

## Print-and-play edition (4 Dec 2026)
Physical pieces the engine does not need:
- **pid tags** (7 per player): one goes on each card you load, so everyone can see who
  loaded it after KILL removes its lock (needed for the loader tie rule and for cards
  with no locks). The engine just remembers the owner.
- **Boot token**: marks the start of the rotation that breaks scheduler ties; it moves one
  seat clockwise each round (the engine's `start_seat`).
- **Score markers** with a +40 back (track runs 0-39).

Program deck: until 4 Dec 2026 the engine dealt from all 160 (input, output) pairs one or two bits apart.
The printed deck is 40 cards with the same 2:3 mix (16 one-bit at 4 VP, 24 two-bit at 8 VP):
each one-bit program uses every input and output once and flips each tile 4 times; each
pair of tiles is flipped 4 times by the two-bit ones; every value is an input 2-3 times and
an output 2-3 times (`PROGRAM_DECK` in `echoes/pnp.py`, checked in `tests/test_pnp.py`).

Simulation, greedy bots in every seat, 1,000 games per row (seed 11). "Level" is the
share of games where the top two finish level on VP before the tie-breaker:

| Program deck | Players | Mean VP | Programs per player | Level | Seat wins % |
|---|---|---|---|---|---|
| all 160 | 2 | 14.2 | 1.25 | 3.7% | 48 / 52 |
| all 160 | 3 | 13.4 | 1.27 | 9.2% | 37 / 33 / 30 |
| all 160 | 4 | 13.6 | 1.35 | 13.4% | 29 / 24 / 23 / 24 |
| all 160 | 5 | 13.7 | 1.42 | 14.0% | 19 / 22 / 19 / 19 / 22 |
| printed 40 | 2 | 14.1 | 1.26 | 4.9% | 50 / 50 |
| printed 40 | 3 | 13.5 | 1.29 | 8.8% | 34 / 36 / 30 |
| printed 40 | 4 | 13.6 | 1.36 | 11.8% | 29 / 24 / 22 / 26 |
| printed 40 | 5 | 13.9 | 1.44 | 14.9% | 21 / 19 / 19 / 21 / 20 |

Reading: no difference beyond noise. **User decision (4 Dec 2026): the digital game deals
from the same 40.** The preset sets `sheet_deck="printed"`; `sheet_deck="all"` keeps the 160
for experiments, and the board's setup offers both. Online games saved before this change
replay with the 160 they were dealt from.

## Deliberately left out of v1
- Operand cards (a second card sets JMP's distance). Good idea, but a third use per
  card is heavy for v1. Candidate for v2.
- Attacks on other registers (e.g. an instruction that flips an opponent's bit).
- 8-bit registers (two hex digits). Would lengthen sheets; try if 4-bit is too quick.

## Open questions
- Pipeline depth and whether locks freeze on the front card (simulation).
- Sheet bonus values versus banked pips (simulation once implemented).
- Ties: settled by the tie-breaker above (shared wins 1-3%).
