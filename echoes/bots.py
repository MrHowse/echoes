"""Bots. Each receives a *determinized* copy of the state (see
GameState.determinize), so it never sees hidden information."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .engine import Action, claimant, legal_actions, resolve_manipulations, step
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

    def evaluate(self, state: GameState, seat: int) -> float:
        if state.game_over:
            vps = [p.vp for p in state.players]
            others = max(v for i, v in enumerate(vps) if i != seat)
            return 100.0 * (vps[seat] - others)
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
                value[who] += self.w.echo * (e.vp + self.w.echo_cube * e.cubes + self.w.echo_card * e.draw)
        others = max(v for i, v in enumerate(value) if i != seat)
        return value[seat] - others


BOTS = {"random": RandomBot, "greedy": GreedyBot}


def make_bot(name: str) -> Bot:
    try:
        return BOTS[name]()
    except KeyError:
        raise ValueError(f"unknown bot {name!r}; choose from {sorted(BOTS)}") from None


def play_game(state: GameState, bots: list[Bot], rng: random.Random) -> GameState:
    """Run a game to the end with one bot per seat."""
    while not state.game_over:
        seat = state.current
        view = state.determinize(seat, rng)
        action = bots[seat].choose(view, seat, rng)
        step(state, action)
    return state
