# Strategy experiments (Dec 2026)

Playtest feedback (4 Dec 2026): "very little strategic option. You play a card you hope to get
and guard it down the stack. There should be more things I can do, more strategy, less guarding."

Four variants, each a switch in `echoes/config.py` (Python engine only), compared with
`python -m echoes.experiments --games 400 --skill-games 100`. Greedy-bot games measure what
the rules make players do; skill games put one Monte Carlo bot against greedy bots and count
its wins: the further above the fair share, the more room the rules leave for skill.

Bots are not people. With 100 skill games a win rate is uncertain by roughly ±5 points (one
standard error), and the seat-spread row is mostly noise at 400 games.

### 3 players (400 greedy games, 100 skill games per variant)

| | base | 1 load/fetch + lock | 2 two programs | 3a fetch + swap program | 3b fetch + lock | 4 eight rounds |
|---|---|---|---|---|---|---|
| turns per player | 12 | 12 | 12 | 12 | 12 | 16 |
| decisions per player (turns + captures) | 17.0 | 18.9 | 16.9 | 17.0 | 17.3 | 22.2 |
| turns: load / fetch / place locks | 43 / 5 / 52% | 58 / 16 / 26% | 42 / 3 / 55% | 43 / 8 / 49% | 45 / 22 / 33% | 40 / 6 / 54% |
| locks placed per player | 12.3 | 13.9 | 12.7 | 11.8 | 11.8 | 16.7 |
| ...on your own cards (guarding) | 27% | 28% | 27% | 26% | 27% | 28% |
| captures per player | 5.0 | 6.9 | 4.9 | 5.0 | 5.3 | 6.2 |
| ...executed (not banked) | 43% | 41% | 42% | 45% | 43% | 43% |
| hijacks per player | 1.9 | 2.3 | 2.0 | 1.9 | 1.9 | 2.6 |
| programs per player | 1.29 | 1.69 | 1.44 | 1.43 | 1.43 | 1.58 |
| KILLs played per player | 0.6 | 0.8 | 0.5 | 0.6 | 0.8 | 0.7 |
| winning score / margin | 17.2 / 3.6 | 22.4 / 4.1 | 18.8 / 4.2 | 18.1 / 3.8 | 18.3 / 3.7 | 20.6 / 3.9 |
| lead changes per game | 2.4 | 3.1 | 2.6 | 2.6 | 2.7 | 2.8 |
| seat win spread (best - worst seat) | 6 pts | 4 pts | 4 pts | 1 pts | 3 pts | 5 pts |
| stronger bot wins (fair share) | 38% (33%) | 56% (33%) | 57% (33%) | 48% (33%) | 46% (33%) | 46% (33%) |

### 4 players (400 greedy games, 100 skill games per variant)

| | base | 1 load/fetch + lock | 2 two programs | 3a fetch + swap program | 3b fetch + lock | 4 eight rounds |
|---|---|---|---|---|---|---|
| turns per player | 12 | 12 | 12 | 12 | 12 | 16 |
| decisions per player (turns + captures) | 16.7 | 18.7 | 16.7 | 16.9 | 17.2 | 21.8 |
| turns: load / fetch / place locks | 41 / 5 / 55% | 56 / 12 / 31% | 40 / 2 / 58% | 42 / 7 / 52% | 44 / 22 / 34% | 38 / 5 / 57% |
| locks placed per player | 13.4 | 15.5 | 13.8 | 12.9 | 12.3 | 18.1 |
| ...on your own cards (guarding) | 23% | 24% | 23% | 23% | 24% | 24% |
| captures per player | 4.7 | 6.7 | 4.7 | 4.9 | 5.2 | 5.8 |
| ...executed (not banked) | 45% | 44% | 44% | 47% | 47% | 46% |
| hijacks per player | 2.2 | 2.6 | 2.2 | 2.1 | 2.1 | 2.7 |
| programs per player | 1.33 | 1.82 | 1.45 | 1.49 | 1.60 | 1.67 |
| KILLs played per player | 0.6 | 0.8 | 0.5 | 0.6 | 0.8 | 0.6 |
| winning score / margin | 17.6 / 3.0 | 23.4 / 3.3 | 19.2 / 3.7 | 18.9 / 3.2 | 19.7 / 2.9 | 21.1 / 3.2 |
| lead changes per game | 3.2 | 3.9 | 3.1 | 3.3 | 3.7 | 3.9 |
| seat win spread (best - worst seat) | 4 pts | 3 pts | 11 pts | 6 pts | 8 pts | 9 pts |
| stronger bot wins (fair share) | 31% (25%) | 43% (25%) | 38% (25%) | 37% (25%) | 30% (25%) | 36% (25%) |

## Reading

- **Base game:** the stronger bot wins only about 5 points above its fair share. Little of
  what it figures out pays off, which matches the playtest. About half of all turns only place locks.
- **1, load/fetch + lock:** the clearest improvement. Lock-only turns fall to about 30%,
  captures, programs and lead changes rise, and it leaves the most room for skill (56% and 43%
  against fair shares of 33% and 25%). Scores rise by about 5 VP.
- **2, two programs:** more room for skill (57% and 38%) but no change in how turns are
  spent; fetch almost disappears.
- **3a, fetch + swap program** and **3b, fetch + lock:** 3b brings fetch back to life (22% of
  turns); both are modest otherwise.
- **4, eight rounds:** more of the same game, a third longer.
- **Guarding:** no variant changes the share of locks placed on your own cards (23-28%). The
  lock war over each card is the core loop; these variants make it shorter or cheaper, not different.

Next: 1 and 2 together, and variants aimed at guarding itself (see the conversation of 4 Dec).
