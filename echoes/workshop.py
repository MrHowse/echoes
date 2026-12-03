"""Run a matrix of rule variants and print one comparison table.

  python -m echoes.workshop --games 100 --players 4,5 --bot mcfast
  python -m echoes.workshop --only base,snake --bot greedy

Seat skew = largest gap between any seat's win rate and a fair share.
With N games, one seat's win rate has a standard error of roughly
sqrt(p(1-p)/N): about 4.3 points at N=100, p=0.25. So differences
smaller than ~8-9 points are not reliable at that sample size.
"""

from __future__ import annotations

import argparse
import statistics
import time
from dataclasses import replace

from .config import GameConfig, race_condition
from .sim import run

VARIANTS: dict[str, dict] = {
    "base": {},
    "no_cascade": dict(final_cascade=False),
    "snake": dict(turn_pattern="snake"),
    "score_order": dict(turn_order="score"),
    "score_final": dict(turn_order="score_final"),
    "hold": dict(turn_structure="hold"),
    "hold_score": dict(turn_structure="hold", turn_order="score"),
    "score_nocascade": dict(turn_order="score", final_cascade=False),
    # Race Condition: the CPU executes the front card at the end of every turn
    "turn_d3": dict(turn_order="score", cpu_cycle="turn", pipeline_depth=3),
    "turn_d5": dict(turn_order="score", cpu_cycle="turn", pipeline_depth=5),
    "turn_d5_frozen": dict(turn_order="score", cpu_cycle="turn", pipeline_depth=5, lock_echo_slot=True),
    "turn_d7_frozen": dict(turn_order="score", cpu_cycle="turn", pipeline_depth=7, lock_echo_slot=True),
}

# Even rotation: every seat starts the same number of rounds (~same turn count).
EVEN_ROUNDS = {2: dict(rounds=6), 3: dict(rounds=6), 4: dict(rounds=4, turns_per_round=3),
               5: dict(rounds=5, turns_per_round=2)}


RACE_VARIANTS: dict[str, dict] = {
    "race": {},
    "race_bonus5": dict(sheet_bonus_per_bit=5),
    "race_depth5": dict(pipeline_depth=5),
    # tuned 2026-12-03: the preset now uses sheet_distances=(1, 2), sheet_bonus_per_bit=4
    "race_v0_sheets": dict(sheet_distances=(2, 3), sheet_bonus_per_bit=3),
    "race_b3": dict(sheet_bonus_per_bit=3),
}


def config_for(name: str, n: int) -> GameConfig:
    if name == "even_rounds":
        return replace(GameConfig(), **EVEN_ROUNDS[n])
    if name in RACE_VARIANTS:
        return race_condition(**RACE_VARIANTS[name])
    return replace(GameConfig(), **VARIANTS[name])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Compare rule variants")
    ap.add_argument("--games", type=int, default=100)
    ap.add_argument("--players", default="4,5")
    ap.add_argument("--bot", default="mcfast")
    ap.add_argument("--only", default=None, help="comma list of variant names")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args(argv)
    names = args.only.split(",") if args.only else list(VARIANTS) + ["even_rounds"]
    print("self% = share of echoes collected by the player whose turn triggered them")
    print("VPtie% = top two on equal VP; shared% = games still a shared win after each tie-breaker"
          " (none / supply / programs-then-supply)")
    print(f"bot={args.bot} games={args.games} per cell")
    print(f"{'variant':<16}{'n':>2}  {'seat win %':<34}{'skew':>6}{'stolen%':>8}{'VP':>6}{'VPtie%':>7}{'self%':>7}{'shared% n/s/p':>17}{'secs':>6}")
    for n in (int(x) for x in args.players.split(",")):
        for name in names:
            t0 = time.perf_counter()
            r = run(n, args.games, [args.bot] * n, config_for(name, n), args.seed)
            g = r["games"]
            wins = [100 * w / g for w in r["seat_wins"]]
            skew = max(abs(w - 100 / n) for w in wins)
            stolen = 100 * r["stolen"] / max(r["echoes"], 1)
            ties = 100 * sum(m == 0 for m in r["margins"]) / g
            selfc = 100 * r["active_captures"] / max(r["echoes"], 1)
            seats = " ".join(f"{w:4.0f}" for w in wins)
            if r["sheets"]:
                seats += f"  sh/p {r['sheets'] / (g * n):.1f}"
            sh = r["shared"]
            shared = "/".join(f"{100 * sh[k] / g:.1f}" for k in ("none", "supply", "programs"))
            print(f"{name:<16}{n:>2}  {seats:<34}{skew:6.1f}{stolen:8.1f}{statistics.mean(r['scores']):6.1f}"
                  f"{ties:7.1f}{selfc:7.1f}{shared:>17}{time.perf_counter() - t0:6.0f}", flush=True)


if __name__ == "__main__":
    main()
