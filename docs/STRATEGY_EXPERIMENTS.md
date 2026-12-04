# Strategy experiments (Dec 2026)

Playtest feedback (4 Dec 2026): "very little strategic option. You play a card you hope to get
and guard it down the stack. There should be more things I can do, more strategy, less guarding."

Variants, each a switch in `echoes/config.py` (Python engine only), compared with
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

## Round 2: combining, and variants aimed at guarding

Four more switches, run the same way (base and variant 1 rerun on the same seeds; they match
round 1 exactly):

- **1+2:** variants 1 and 2 together.
- **A, hijack consolation** (`hijack_consolation=2`): when someone else captures your card,
  you score 2 VP. Aim: losing a card hurts less, so guarding it matters less.
- **B, secret locks** (`secret_locks=3`): no place-locks turn. At the start of each round
  (from round 2, once the stack holds cards), every player places up to 3 locks in secret;
  all are revealed together. Placing them does not use a turn. Bots cannot see rivals'
  secret locks (they are hidden in each bot's view of the game).
- **C, stronger instructions:** ADD scores 2 VP, FORK gives 2 locks, FETCH draws 2, LOCK
  places 3, KILL removes 3. The same effects, each worth more; no new kinds of effect.

### 3 players (400 greedy games, 100 skill games per variant)

| | base | 1 load/fetch + lock | 1+2 | A hijack +2 VP to owner | B secret locks (3/round) | C stronger instructions |
|---|---|---|---|---|---|---|
| turns per player | 12 | 12 | 12 | 12 | 12 | 12 |
| decisions per player (turns + captures) | 17.0 | 18.9 | 18.8 | 17.1 | 21.0 | 17.4 |
| turns: load / fetch / place locks | 43 / 5 / 52% | 58 / 16 / 26% | 58 / 14 / 28% | 44 / 6 / 50% | 81 / 19 / 0% | 46 / 2 / 52% |
| locks placed per player | 12.3 | 13.9 | 14.1 | 12.1 | 15.0 | 13.1 |
| ...on your own cards (guarding) | 27% | 28% | 28% | 25% | 10% | 26% |
| captures per player | 5.0 | 6.9 | 6.8 | 5.1 | 9.0 | 5.4 |
| ...executed (not banked) | 43% | 41% | 39% | 41% | 38% | 41% |
| hijacks per player | 1.9 | 2.3 | 2.4 | 2.0 | 2.8 | 2.2 |
| programs per player | 1.29 | 1.69 | 1.88 | 1.28 | 1.91 | 1.36 |
| KILLs played per player | 0.6 | 0.8 | 0.8 | 0.6 | 0.9 | 0.6 |
| winning score / margin | 17.2 / 3.6 | 22.4 / 4.1 | 24.4 / 4.8 | 21.3 / 3.7 | 28.1 / 6.1 | 19.3 / 3.8 |
| lead changes per game | 2.4 | 3.1 | 3.0 | 3.3 | 3.1 | 2.8 |
| seat win spread (best - worst seat) | 6 pts | 4 pts | 4 pts | 11 pts | 11 pts | 2 pts |
| stronger bot wins (fair share) | 38% (33%) | 56% (33%) | 47% (33%) | 49% (33%) | 44% (33%) | 38% (33%) |

### 4 players (400 greedy games, 100 skill games per variant)

| | base | 1 load/fetch + lock | 1+2 | A hijack +2 VP to owner | B secret locks (3/round) | C stronger instructions |
|---|---|---|---|---|---|---|
| turns per player | 12 | 12 | 12 | 12 | 12 | 12 |
| decisions per player (turns + captures) | 16.7 | 18.7 | 18.6 | 16.9 | 21.0 | 17.2 |
| turns: load / fetch / place locks | 41 / 5 / 55% | 56 / 12 / 31% | 56 / 11 / 33% | 42 / 5 / 53% | 81 / 19 / 0% | 45 / 2 / 53% |
| locks placed per player | 13.4 | 15.5 | 15.8 | 13.0 | 15.5 | 13.9 |
| ...on your own cards (guarding) | 23% | 24% | 24% | 21% | 8% | 22% |
| captures per player | 4.7 | 6.7 | 6.6 | 4.9 | 9.0 | 5.2 |
| ...executed (not banked) | 45% | 44% | 41% | 44% | 40% | 45% |
| hijacks per player | 2.2 | 2.6 | 2.6 | 2.3 | 2.4 | 2.3 |
| programs per player | 1.33 | 1.82 | 1.92 | 1.38 | 2.11 | 1.49 |
| KILLs played per player | 0.6 | 0.8 | 0.7 | 0.6 | 0.9 | 0.6 |
| winning score / margin | 17.6 / 3.0 | 23.4 / 3.3 | 25.1 / 3.9 | 22.9 / 3.1 | 30.5 / 5.1 | 20.4 / 3.0 |
| lead changes per game | 3.2 | 3.9 | 3.7 | 4.2 | 4.1 | 3.7 |
| seat win spread (best - worst seat) | 4 pts | 3 pts | 2 pts | 4 pts | 4 pts | 2 pts |
| stronger bot wins (fair share) | 31% (25%) | 43% (25%) | 42% (25%) | 38% (25%) | 45% (25%) | 32% (25%) |

### Reading (round 2)

With 100 skill games, a difference between two variants' skill win rates needs to be more
than about 14 points before I would trust it (two standard errors of the difference).

- **B, secret locks, is the only variant that changes guarding:** 8-10% of locks go on your
  own cards, against 23-28% everywhere else. Every turn is a load or a fetch, captures nearly
  double (9 per player against 5), programs rise to about 2 per player, and it leaves clear
  room for skill (44% and 45% against fair shares of 33% and 25%). Costs: scores rise by
  about 11-13 VP and winning margins widen (6.1 against 3.6 at 3 players); 3-player seat
  spread of 11 points may be noise. Caution: the low guard share may partly come from the
  bots. A greedy bot cannot see rivals' secret locks, so it may assume its own card is safe
  and place elsewhere; people may guard more. A playtest is the real test.
- **A, hijack consolation:** guarding barely moves (25% and 21%). Scores rise by 4-5 VP,
  lead changes rise. Skill 49% and 38%: above base, but within noise of it.
- **C, stronger instructions:** close to the base game on every row. Making cards worth more
  does not make players do anything different.
- **1+2:** no better than variant 1 alone (47% and 42% against 56% and 43%, within noise).
  Programs rise a little.
- **Physical cost of B:** secret placement needs a way to hide locks until the reveal,
  e.g. a small screen and numbered position tokens, or locks held in a closed hand.

Next, if B is worth a hand playtest: try B with variant 2 (two programs), and B with 2
secret locks per round instead of 3.

## Now optional rules (4 Dec 2026)

At the user's request, variant 1 and variant B are optional rules at game setup, as the
modules `lock-and-load` (`bonus_lock="any"`) and `secret-locks` (`secret_locks=3`). They are
in both engines (parity games in `web/parity.js`), offered on the online new-game form and in
the offline board's setup, and explained on the rules page. Games record their edition
(e.g. `1.1+secret-locks`), so playtest stats for each mix stay apart.
