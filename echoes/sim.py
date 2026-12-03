"""Batch simulator.

Examples:
  python -m echoes.sim --games 200 --players 2,3,4,5
  python -m echoes.sim --games 200 --players 4 --seats greedy,random,random,random
  python -m echoes.sim --games 200 --players 4 --echo-to-owner      # "pure A" variant
  python -m echoes.sim --games 200 --players 4 --set track_length=3 --set rounds=7
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields, replace

from .bots import make_bot, play_game
from .config import GameConfig, race_condition
from .config import TIE_BREAKS
from .engine import winners
from .state import new_game


def _play_one(job: tuple) -> dict:
    """Play one game in a worker process; return a picklable summary."""
    num_players, lineup, config, game_seed, bot_seed = job
    bots = [make_bot(n) for n in lineup]
    state = new_game(num_players, config, seed=game_seed, keep_log=False)
    play_game(state, bots, random.Random(bot_seed))
    st = state.stats
    shared = {r: len(winners(state, r)) > 1 for r in TIE_BREAKS}
    return dict(lineup=lineup, winners=winners(state), shared=shared, vps=[p.vp for p in state.players],
                echoes=st.echoes, stolen=st.stolen, fizzled=st.fizzled,
                manip_fizzled=st.manip_fizzled, active_captures=st.active_captures, sheets=st.sheets,
                actions=dict(st.actions),
                by_type={k: list(v) for k, v in st.by_type.items()})


def run(num_players: int, games: int, seats: list[str], config: GameConfig, seed: int,
        workers: int | None = None) -> dict:
    rng = random.Random(seed)
    jobs = []
    for g in range(games):
        # Rotate the bot line-up so seat effects and bot effects separate.
        lineup = seats[g % num_players:] + seats[:g % num_players]
        jobs.append((num_players, lineup, config, rng.randrange(2**31), rng.randrange(2**31)))
    workers = workers or os.cpu_count() or 1
    if workers > 1 and games > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(_play_one, jobs, chunksize=max(1, games // (workers * 4))))
    else:
        results = [_play_one(j) for j in jobs]

    seat_wins = [0.0] * num_players
    bot_wins: dict[str, float] = {}
    bot_seats: dict[str, int] = {}
    scores: list[int] = []
    margins: list[int] = []
    echoes = stolen = fizzled = manip_fizzled = active = 0
    actions = {"play": 0, "draw": 0, "commit": 0, "pass": 0}
    by_type: dict[str, list[int]] = {}
    sheets = 0
    shared = {r: 0 for r in TIE_BREAKS}
    for res in results:
        for r, v in res["shared"].items():
            shared[r] += v
        active += res["active_captures"]
        sheets += res["sheets"]
        lineup, w = res["lineup"], res["winners"]
        for i in w:
            seat_wins[i] += 1 / len(w)
            bot_wins[lineup[i]] = bot_wins.get(lineup[i], 0) + 1 / len(w)
        for n in lineup:
            bot_seats[n] = bot_seats.get(n, 0) + 1
        vps = sorted(res["vps"], reverse=True)
        scores.extend(vps)
        margins.append(vps[0] - vps[1])
        echoes += res["echoes"]
        stolen += res["stolen"]
        fizzled += res["fizzled"]
        manip_fizzled += res["manip_fizzled"]
        for k, v in res["actions"].items():
            actions[k] = actions.get(k, 0) + v
        for k, v in res["by_type"].items():
            acc = by_type.setdefault(k, [0, 0, 0])
            for j in range(3):
                acc[j] += v[j]
    return dict(
        n=num_players, games=games, seat_wins=seat_wins, bot_wins=bot_wins, bot_seats=bot_seats,
        scores=scores, margins=margins, echoes=echoes, stolen=stolen, fizzled=fizzled,
        manip_fizzled=manip_fizzled, active_captures=active, sheets=sheets, shared=shared, actions=actions, by_type=by_type,
    )


def report(r: dict) -> str:
    n, g = r["n"], r["games"]
    out = [f"\n=== {n} players, {g} games ==="]
    exp = 100 / n
    out.append("Seat win %:   " + "  ".join(f"{chr(65 + i)} {100 * w / g:5.1f}" for i, w in enumerate(r["seat_wins"]))
               + f"   (fair = {exp:.1f})")
    if len(r["bot_wins"]) > 1:
        out.append("Bot win %/seat: " + "  ".join(
            f"{b} {100 * r['bot_wins'].get(b, 0) / r['bot_seats'][b]:.1f}" for b in sorted(r["bot_seats"])))
    out.append(f"Final VP: mean {statistics.mean(r['scores']):.1f}, sd {statistics.pstdev(r['scores']):.1f};"
               f"  winning margin: mean {statistics.mean(r['margins']):.1f}, "
               f"ties for 1st {100 * sum(m == 0 for m in r['margins']) / g:.1f}%")
    e = max(r["echoes"], 1)
    out.append(f"Echoes per game {r['echoes'] / g:.1f}: stolen {100 * r['stolen'] / e:.1f}%, "
               f"fizzled {100 * r['fizzled'] / e:.1f}%;  manipulations fizzled {r['manip_fizzled'] / g:.2f}/game")
    total = max(sum(r["actions"].values()), 1)
    if r["sheets"] or "execute" in r["actions"]:
        ex, bk = r["actions"].get("execute", 0), r["actions"].get("bank", 0)
        out.append(f"Payload: {r['sheets'] / (g * n):.2f} sheets per player per game; "
                   f"captures executed {100 * ex / max(ex + bk, 1):.0f}%, banked {100 * bk / max(ex + bk, 1):.0f}%")
    out.append("Action mix:   " + "  ".join(f"{k} {100 * v / total:.0f}%" for k, v in r["actions"].items() if v))
    out.append("Card type     played/game  echo VP/play  stolen%")
    for k, (played, evp, st) in r["by_type"].items():
        out.append(f"  {k:<11} {played / g:8.2f}  {evp / max(played, 1):11.2f}  {100 * st / max(played, 1):7.1f}")
    return "\n".join(out)


def parse_overrides(pairs: list[str]) -> dict:
    types = {f.name: f.type for f in fields(GameConfig)}
    out: dict = {}
    for pair in pairs:
        key, _, val = pair.partition("=")
        if key not in types or key == "deck":
            raise SystemExit(f"unknown config key {key!r}")
        t = str(types[key])
        out[key] = (val.lower() in ("1", "true", "yes")) if "bool" in t else int(val) if "int" in t else val
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Simulate Contested Echoes with bots")
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--players", default="2,3,4,5", help="comma list of player counts")
    ap.add_argument("--seats", default=None, help="comma list of bot names per seat (default: all greedy)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=None, help="parallel processes (default: all cores)")
    ap.add_argument("--echo-to-owner", action="store_true", help="pure-A variant: echoes always pay the owner")
    ap.add_argument("--race", action="store_true", help="use the Race Condition preset")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a GameConfig field")
    args = ap.parse_args(argv)

    config = replace(race_condition() if args.race else GameConfig(), **parse_overrides(args.set))
    if args.echo_to_owner:
        config = replace(config, echo_to_owner=True)
    for n in (int(x) for x in args.players.split(",")):
        seats = args.seats.split(",") if args.seats else ["greedy"] * n
        if len(seats) != n:
            raise SystemExit(f"--seats needs {n} names for {n} players")
        t0 = time.perf_counter()
        r = run(n, args.games, seats, config, args.seed, args.workers)
        print(report(r))
        print(f"({time.perf_counter() - t0:.1f}s)")


if __name__ == "__main__":
    main()
