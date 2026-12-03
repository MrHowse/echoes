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
  draw a new sheet and **reset your register to its INPUT** (as built; this keeps every
  sheet a true input -> output program and makes its distance known in advance).
  Alternative to test: ignore the new INPUT and carry on from the current register.
- Sheet bonus = 3 VP per bit the sheet needs flipped (a 2-bit sheet is worth 6, 3-bit 9).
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

## Deliberately left out of v1
- Operand cards (a second card sets JMP's distance). Good idea, but a third use per
  card is heavy for v1. Candidate for v2.
- Attacks on other registers (e.g. an instruction that flips an opponent's bit).
- 8-bit registers (two hex digits). Would lengthen sheets; try if 4-bit is too quick.

## Open questions
- Pipeline depth and whether locks freeze on the front card (simulation).
- Sheet bonus values versus banked pips (simulation once implemented).
- Tie problem: payload bonuses should add score variance; verify.
