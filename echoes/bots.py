"""Bots. Each receives a *determinized* copy of the state (see
GameState.determinize), so it never sees hidden information."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from .cards import bits
from .engine import Action, claimant, held_programs, legal_actions, resolve_manipulations, stack_trace, step
from .state import GameState


class Bot:
    name = "bot"

    def choose(self, state: GameState, seat: int, rng: random.Random) -> Action:
        raise NotImplementedError


class RandomBot(Bot):
    name = "random"

    def choose(self, state: GameState, seat: int, rng: random.Random) -> Action:
        # Pick an action *kind* first, so the many commit combinations
        # don't drown out play/draw.
        acts = legal_actions(state)
        kinds = sorted({a.kind for a in acts})
        k = rng.choice(kinds)
        return rng.choice([a for a in acts if a.kind == k])


@dataclass
class Weights:
    cube: float = 0.6        # value of a cube in supply/on board, scaled by game time left
    card: float = 0.8        # value of a card in hand, scaled by game time left
    echo: float = 0.8        # share of an echo's value credited to its current claimant
    echo_cube: float = 0.6   # VP-equivalent of a cube gained by an echo
    echo_card: float = 0.7   # VP-equivalent of a card drawn by an echo
    sheet: float = 0.6       # share of a sheet's bonus credited per fraction of distance closed


class GreedyBot(Bot):
    """One-ply lookahead: try every legal action on a copy, preview the
    round-end manipulations, and score the position as
    (my value) - (best opponent's value)."""

    name = "greedy"

    def __init__(self, weights: Weights | None = None, noise: float = 0.05):
        self.w = weights or Weights()
        self.noise = noise

    def choose(self, state: GameState, seat: int, rng: random.Random) -> Action:
        best, best_score = None, float("-inf")
        for a in legal_actions(state):
            s = state.clone()
            step(s, a)
            score = self.evaluate(s, seat) + rng.uniform(0, self.noise)
            if score > best_score:
                best, best_score = a, score
        assert best is not None
        return best

    def evaluate(self, state: GameState, seat: int, preview_manips: bool = True) -> float:
        if state.game_over:
            vps = [p.vp for p in state.players]
            others = max(v for i, v in enumerate(vps) if i != seat)
            return 100.0 * (vps[seat] - others)
        if state.config.cpu_cycle == "stack":
            return self.stack_value(state, seat)
        preview = state
        if preview_manips and state.pending:
            preview = state.clone()
            resolve_manipulations(preview)
        cfg = state.config
        time_left = (cfg.rounds - state.round + 1) / cfg.rounds
        value = [0.0] * state.num_players
        for i, p in enumerate(state.players):
            value[i] += p.vp + time_left * (self.w.cube * p.supply + self.w.card * len(p.hand))
        for tc in preview.track_cards():
            for i, n in enumerate(tc.cubes):
                value[i] += time_left * self.w.cube * n   # cubes come home eventually
            who = claimant(tc, preview)
            if who is not None:
                e = state.table[tc.card].echo
                v = e.vp + self.w.echo_cube * e.cubes + self.w.echo_card * e.draw
                if cfg.payload:
                    v += self.data_value(state, who, state.data[tc.card])
                value[who] += self.w.echo * v
        if cfg.payload:
            for i in range(state.num_players):
                value[i] += self.sheet_progress(state, i, time_left)
            for who, card in state.decisions:      # captured, not yet decided
                value[who] += self.data_value(state, who, state.data[card])
        others = max(v for i, v in enumerate(value) if i != seat)
        return value[seat] - others

    def stack_value(self, state: GameState, seat: int) -> float:
        """Score the projected delivery (including any swaps/copies above earlier
        code). During loading, also value the chance to retrieve the outgoing data.
        Other players' targets are guesses from determinize(), never their secrets."""
        projected = stack_trace(state)[0][-1] if state.pending else [
            state.data[c] if c is not None else None for c in state.memory]
        if state.decisions:
            projected = [None] * state.num_players
            for i, d in state.decisions:
                projected[i] = d
        values = []
        for i, p in enumerate(state.players):
            sh = state.sheets[i]
            score = p.vp
            if sh:
                need = state.registers[i] ^ sh.out
                distance = bits(need)
                def gain(d):
                    if d is None:
                        return 0
                    after = bits(need ^ d)
                    if after == 0:
                        return sh.bonus
                    return max(0, distance - after) * (2 if state.round < state.config.rounds else 0)

                progress = 2 * (bits(sh.inp ^ sh.out) - distance) if state.round < state.config.rounds else 0
                score += progress + gain(projected[i]) if projected[i] != need else sh.bonus
                if not state.pending and not state.decisions:
                    score += 0.65 * gain(projected[(i + 1) % state.num_players])
            values.append(score)
        return values[seat] - max(v for i, v in enumerate(values) if i != seat)

    def sheet_progress(self, state: GameState, i: int, time_left: float) -> float:
        """Partial credit for being close to completing a program (the best one held)."""
        best = 0.0
        for sh in held_programs(state, i):
            start = max(1, bits(sh.inp ^ sh.out))
            dist = bits(state.registers[i] ^ sh.out)
            closed = max(0.0, (start - dist) / start)
            best = max(best, self.w.sheet * sh.bonus * closed * min(1.0, 2 * time_left))
        return best

    def data_value(self, state: GameState, i: int, d: int) -> float:
        """What a captured data pattern is worth to seat i: its pips if banked,
        or the program progress it buys if executed, whichever is more."""
        pips = bits(d)
        best = pips
        for sh in held_programs(state, i):
            d0 = bits(state.registers[i] ^ sh.out)
            d1 = bits(state.registers[i] ^ d ^ sh.out)
            if d1 == 0:
                best = max(best, sh.bonus)
            elif d1 < d0:
                start = max(1, bits(sh.inp ^ sh.out))
                best = max(best, self.w.sheet * sh.bonus * (d0 - d1) / start)
        return best


def random_action(state: GameState, rng: random.Random) -> Action:
    """Uniform over action kinds, then over that kind's options."""
    acts = legal_actions(state)
    kinds = sorted({a.kind for a in acts})
    k = rng.choice(kinds)
    return rng.choice([a for a in acts if a.kind == k])


class MonteCarloBot(Bot):
    """Determinized flat Monte Carlo search.

    1. Shortlist the `candidates` best actions by one-ply greedy score.
    2. For each of `samples` imagined worlds (hidden cards re-dealt at random),
       play every shortlisted action, then let ALL players continue with a
       fast rollout policy for `horizon` more rounds (None = to game end).
    3. Score the outcome (VP margin over the best opponent, plus a win bonus
       at game end) and pick the action with the best average.

    The rollouts are what make it anticipate replies, which the greedy bot
    cannot: "if I commit here, what will the next players do about it?"
    The same imagined worlds are reused for every candidate (common random
    numbers), so candidates are compared fairly.
    """

    name = "mc"

    def __init__(self, candidates: int = 6, samples: int = 16, horizon: int | None = 1,
                 rollout_k: int = 3, epsilon: float = 0.15, win_bonus: float = 3.0):
        self.candidates = candidates
        self.samples = samples
        self.horizon = horizon
        self.rollout_k = rollout_k
        self.epsilon = epsilon
        self.win_bonus = win_bonus
        self.greedy = GreedyBot(noise=0.0)

    def choose(self, state: GameState, seat: int, rng: random.Random) -> Action:
        acts = legal_actions(state)
        if len(acts) == 1:
            return acts[0]
        scored = []
        for a in acts:
            s = state.clone()
            step(s, a)
            scored.append((self.greedy.evaluate(s, seat), rng.random(), a))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        cands = [a for _, _, a in scored[:self.candidates]]
        # Keep one Draw in the shortlist so it is always properly considered.
        draw = next((a for a in acts if a.kind == "draw"), None)
        if draw is not None and draw not in cands:
            cands.append(draw)
        stop_round = None if self.horizon is None else state.round + self.horizon
        totals = [0.0] * len(cands)
        for _ in range(self.samples):
            world = rng.randrange(2**31)
            for i, a in enumerate(cands):
                r = random.Random(world)
                s = state.determinize(seat, r)
                step(s, a)
                self._rollout(s, r, stop_round)
                totals[i] += self._value(s, seat)
        best = max(range(len(cands)), key=lambda i: totals[i])
        return cands[best]

    def _rollout(self, s: GameState, r: random.Random, stop_round: int | None) -> None:
        while not s.game_over and (stop_round is None or s.round <= stop_round):
            if r.random() < self.epsilon:
                step(s, random_action(s, r))
                continue
            acts = legal_actions(s)
            if len(acts) > self.rollout_k:
                # sample kind-first so commits don't crowd out other options
                pool = [random_action(s, r) for _ in range(self.rollout_k)]
            else:
                pool = acts
            me = s.current
            best, best_v = pool[0], float("-inf")
            for a in pool:
                t = s.clone()
                step(t, a)
                v = self.greedy.evaluate(t, me, preview_manips=False)
                if v > best_v:
                    best, best_v = a, v
            step(s, best)

    def _value(self, s: GameState, seat: int) -> float:
        if s.game_over:
            vps = [p.vp for p in s.players]
            margin = vps[seat] - max(v for i, v in enumerate(vps) if i != seat)
            return margin + (self.win_bonus if margin > 0 else 0.0)
        return self.greedy.evaluate(s, seat)


BOTS = {
    "random": RandomBot,
    "greedy": GreedyBot,
    "mc": MonteCarloBot,
    "mcfast": lambda: MonteCarloBot(candidates=4, samples=8),
    "mcdeep": lambda: MonteCarloBot(candidates=8, samples=32, horizon=2),
}


def make_bot(name: str) -> Bot:
    try:
        return BOTS[name]()
    except KeyError:
        raise ValueError(f"unknown bot {name!r}; choose from {sorted(BOTS)}") from None


def play_game(state: GameState, bots: list[Bot], rng: random.Random,
              observe: Callable[[GameState], None] | None = None) -> GameState:
    """Run a game to the end with one bot per seat."""
    while not state.game_over:
        seat = state.current
        view = state.determinize(seat, rng)
        action = bots[seat].choose(view, seat, rng)
        step(state, action)
        if observe is not None:
            observe(state)
    return state
