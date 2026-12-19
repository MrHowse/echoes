"""The browser engine (web/engine.js) must play exactly like the Python one.

Fixtures are recorded by `node web/parity.js > tests/fixtures/parity.json`.
Each game's shuffles are replayed here, every action is applied, and the
full game log must match line for line. Re-record after any rule change.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from echoes.config import GameConfig, race_condition, race_v2
from echoes.engine import Action, step, validate, winners
from echoes.state import Sheet, new_game

GAMES = json.loads((Path(__file__).parent / "fixtures" / "parity.json").read_text())


class ReplayRng:
    def __init__(self, shuffles):
        self.shuffles = iter(shuffles)

    def shuffle(self, x):
        rec = [Sheet(r["inp"], r["out"], r["bonus"]) if isinstance(r, dict) else r for r in next(self.shuffles)]
        key = lambda v: (v.inp, v.out, v.bonus) if isinstance(v, Sheet) else (v,)  # noqa: E731
        assert sorted(rec, key=key) == sorted(x, key=key), "shuffle applied to different items"
        x[:] = rec


def config_from(spec: dict) -> GameConfig:
    spec = dict(spec)
    preset = spec.pop("preset", None)
    if preset == "race2":
        return race_v2(**spec)
    for k in ("sheet_distances", "modules"):
        if k in spec:
            spec[k] = tuple(spec[k])
    return race_condition(**spec) if preset == "race" else replace(GameConfig(), **spec)


@pytest.mark.parametrize("game", GAMES, ids=lambda g: f"{g['n']}p-{'-'.join(f'{k}={v}' for k, v in g['config'].items()) or 'base'}")
def test_js_and_python_engines_agree(game):
    cfg = config_from(game["config"])
    # V2 also shares its shuffle algorithm. Replay directly from the seed.
    s = (new_game(game["n"], cfg, seed=game["seed"]) if "seed" in game else
         new_game(game["n"], cfg, rng=ReplayRng(game["shuffles"])))
    for a in game["actions"]:
        if cfg.cpu_cycle == "stack":
            assert isinstance(validate(s, a["kind"], a["card"], a["targets"]), Action)
        step(s, Action(a["kind"], a["card"], tuple(a["targets"]), tuple(a.get("extra", ()))))
    assert s.game_over
    assert s.log[1:] == game["log"]
    assert [p.vp for p in s.players] == game["vps"]
    assert [p.programs for p in s.players] == game["programs"]
    assert winners(s) == game["winners"]
    if cfg.cpu_cycle == "stack":
        assert s.registers == game["registers"] and s.stats.stolen == game["stolen"]
        assert [p.hand for p in s.players] == game["hands"]
        assert [list(p.program_rounds) for p in s.players] == game["rounds"]
        assert (s.memory, s.deck, s.discard) == (game["memory"], game["deck"], game["discard"])
