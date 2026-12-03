# Contested Echoes — design notes (v0)

Working title. Theme to follow the mechanic.

## Brief
- Digital first (rules engine + bots + playable client), physical later. Commercial pitch.
- 2–5 players, best at 3–4, 30–50 min, medium weight.
- **Physical constraint:** every rule must stay doable with cards, a track board and
  coloured cubes. No hidden bookkeeping that only a computer could track.

## Core idea
You put actions into the future, but the future doesn't remember who sent them.
Each card has a small **NOW** effect (for you, immediately) and a bigger **ECHO**
effect that fires a few rounds later for **whoever has the most cubes on it**.

## Rules v0 (what the engine implements)
- Setup: deal 5 cards each; 5 cubes in supply, 5 in reserve (10 per colour).
- Track: Incoming, Slot 1, Slot 2 (Slot 2 = echoes this round).
- **Play phase:** starting with the start player, everyone takes 2 turns, one at a time.
  On a turn, do one of:
  - **Play** a card: NOW effect happens; the card goes to Incoming with one of your
    cubes on it. Manipulation cards name targets now (face up) and resolve at round end.
  - **Draw** 2 (hand limit 7).
  - **Commit** up to 2 cubes from supply onto any cards on the track.
- **Resolution:** (a) manipulations resolve in the order they were played;
  (b) Slot 2 echoes; cubes go home; (c) the track shifts, so Incoming becomes Slot 1.
- Claimant = most cubes. Ties: the owner wins if tied; otherwise the echo fizzles.
- Start player passes left. 6 rounds, then a final cascade (the rest of the track echoes).
- Most VP wins. Ties are broken by cubes in supply.

## Switches (GameConfig) for comparing variants
`echo_to_owner` (pure A), `tie_rule`, `final_cascade`, `lock_echo_slot`,
`track_length`, `rounds`, `turns_per_round`, hand/draw/cube numbers, deck contents.

## First simulation findings (2 Dec 2026, one-ply greedy bots)
Caveat: the greedy bot looks one move ahead. It can't anticipate replies, which
probably exaggerates last-word effects. Treat these as leads, not verdicts.

1. **Seat imbalance at 4–5 players (serious).** 4p seat win %: A 39.5, B 9.2, C 20.3,
   D 31.0. The pattern fits a *last-word* advantage. The player who acts last in the
   final round, before the cascade, wins most. With 6 rounds the start-player rotation
   is also uneven (6 isn't a multiple of 4 or 5).
   - Pure A (echoes always pay the owner) is fair: 22.9–26.8%. So contesting causes it.
   - Turning off the final cascade helps (A 33.2, B 17.2), but not enough.
   - Locking the echo slot made it **worse** (A 54.6). Rejected for now.
2. **Contesting is the game.** About 54% of actions are Commits. Pure A drops Commits
   to 1% and becomes near-solitaire. B is what creates the interaction.
3. **Steal rate is about 33% at 2p and 47% at 5p; Windfall is stolen 56–60% at 4–5p.** The
   Critic's worry that "ownership stops mattering" is plausible. Ask human testers
   whether it *feels* bad.
4. **Draw is almost never chosen (1–2%).** It's either too weak or undervalued by the bot.
5. **Delay/Rush/Swap are rarely played (~1 per game each).** NOW: nothing, ECHO: +2 is weak.
6. **Ties for 1st are 14–20%.** Scores are low (~14 VP), so the tiebreak matters too much.
7. Greedy beats random 99% of the time at 4p, so the bot is at least competent.

## Last-word workshop (3 Dec 2026, Monte Carlo bots in every seat, 100 games per cell)
"Skew" = largest gap between any seat's win % and a fair share. With 100 games,
pure chance gives a median skew of about 6 and a 90th percentile of about 9, so
only skews clearly above ~10 are evidence of a real seat bias.

| Variant | 4p seat win % | 4p skew | 5p seat win % | 5p skew | Ties for 1st (4p/5p) |
|---|---|---|---|---|---|
| base (rotate, cascade) | 38 16 18 28 | 13.0 | 4 12 19 30 34 | 15.7 | 18 / 14 |
| no_cascade | 19 21 25 35 | 9.8 | 11 14 23 30 21 | 10.2 | 17 / 23 |
| snake | 11 39 26 23 | 14.0 | 28 14 24 26 8 | 12.2 | 13 / 23 |
| score_order (leader first every round) | 32 19 26 23 | 6.8 | 22 21 14 18 24 | 6.0 | 15 / 21 |
| score_final (leader first, final round) | 26 14 25 34 | 10.5 | 18 25 18 20 18 | 5.0 | 22 / 34 |
| hold (pass and come back) | 32 16 28 24 | 9.5 | 8 12 18 34 28 | 14.5 | 18 / 14 |
| hold + score order | 32 22 25 20 | 7.3 | 16 16 21 30 18 | 9.5 | 24 / 22 |
| score order + no cascade | 29 26 22 23 | 3.8 | 22 18 19 21 19 | 2.5 | 27 / 35 |
| even rounds | 16 37 35 12 | 12.5 | 16 13 26 41 4 | 20.8 | 15 / 19 |

Readings:
- The bias is real (base is outside chance at both counts) and it is about who acts
  last at the end, not about uneven rotation: even rounds made it *worse*.
- Score order (trailing player acts last) is the only change that works on its own.
  With no cascade as well, it is the fairest result, but this sample cannot reliably
  separate it from score order alone.
- Removing the cascade drops VP (~15 to ~12) and raises ties for 1st to 27-35%.
  The tie problem is now the main cost.
- Hold is under-tested: bots pass only ~2% of the time. Human playtest needed.
- Snake and even rounds just move the advantage to another seat.

## Open questions
- How to fix last-word: rounds a multiple of player count? Final-round order
  by reverse score? Hidden or simultaneous commits (conflicts with "everything visible")?
  A turn-order track bought with cubes?
- Is a ~45% steal rate exciting or deflating?
- Should the owner get a consolation (e.g. 1 VP) when an echo is stolen?
- Better bots: determinized Monte Carlo / MCTS, so findings don't depend on one-ply bias.
