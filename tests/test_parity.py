"""The browser engine (web/engine.js) must play exactly like the Python one.

Fixtures are recorded by `node web/parity.js > tests/fixtures/parity.json`.
Each game's shuffles are replayed here, every action is applied, and the
full game log must match line for line. Re-record after any rule change.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from echoes.config import GameConfig
from echoes.engine import Action, step
from echoes.state import new_game

GAMES = json.loads((Path(__file__).parent / "fixtures" / "parity.json").read_text())


class ReplayRng:
    def __init__(self, shuffles):
        self.shuffles = iter(shuffles)

    def shuffle(self, x):
        rec = next(self.shuffles)
        assert sorted(rec) == sorted(x), "shuffle applied to different cards"
        x[:] = rec


@pytest.mark.parametrize("game", GAMES, ids=lambda g: f"{g['n']}p-{'-'.join(f'{k}={v}' for k, v in g['config'].items()) or 'base'}")
def test_js_and_python_engines_agree(game):
    cfg = replace(GameConfig(), **game["config"])
    s = new_game(game["n"], cfg, rng=ReplayRng(game["shuffles"]))
    for a in game["actions"]:
        step(s, Action(a["kind"], a["card"], tuple(a["targets"])))
    assert s.game_over
    assert s.log[1:] == game["log"]
    assert [p.vp for p in s.players] == game["vps"]
