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

## Open questions
- How to fix last-word: rounds a multiple of player count? Final-round order
  by reverse score? Hidden or simultaneous commits (conflicts with "everything visible")?
  A turn-order track bought with cubes?
- Is a ~45% steal rate exciting or deflating?
- Should the owner get a consolation (e.g. 1 VP) when an echo is stolen?
- Better bots: determinized Monte Carlo / MCTS, so findings don't depend on one-ply bias.
