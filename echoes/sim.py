"""Batch simulator.

Examples:
  python -m echoes.sim --games 200 --players 2,3,4,5
  python -m echoes.sim --games 200 --players 4 --seats greedy,random,random,random
  python -m echoes.sim --games 200 --players 4 --echo-to-owner      # "pure A" variant
  python -m echoes.sim --games 200 --players 4 --set track_length=3 --set rounds=7
  python -m echoes.sim --compare --games 200 --players 3,4
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields, replace

from .bots import make_bot, play_game
from .config import TIE_BREAKS, GameConfig, race_condition, race_v2
from .engine import stack_trace, winners
from .state import GameState, new_game


def patch_impact(s: GameState) -> Counter:
    """After a CPU run, replay without each patch while holding all other plays fixed.
    Count opportunities, before anyone chooses whether to apply the delivery."""
    impact = Counter()
    if len(s.decisions) != s.num_players:
        return impact
    delivered = dict(s.decisions)
    needs = {i: s.registers[i] ^ sh.out for i, sh in enumerate(s.sheets) if sh}
    for k, op in enumerate(s.pending):
        if op.kind == "nop":
            continue
        without = replace(s, pending=s.pending[:k] + s.pending[k+1:])
        prior = stack_trace(without)[0][-1]
        impact["changed"] += any(prior[i] != d for i, d in delivered.items())
        impact["repair"] += any(i == op.seat and prior[i] != need == delivered[i] for i, need in needs.items())
        impact["deny"] += any(i != op.seat and prior[i] == need != delivered[i] for i, need in needs.items())
    return impact


def _play_one(job: tuple) -> dict:
    """Play one game in a worker process; return a picklable summary."""
    num_players, lineup, config, game_seed, bot_seed = job
    bots = [make_bot(n) for n in lineup]
    state = new_game(num_players, config, seed=game_seed, keep_log=False)
    impact = Counter()

    def observe(s):
        if s.decisions:
            impact.update(patch_impact(s))

    play_game(state, bots, random.Random(bot_seed), observe if config.cpu_cycle == "stack" else None)
    st = state.stats
    shared = {r: len(winners(state, r)) > 1 for r in TIE_BREAKS}
    return dict(lineup=lineup, winners=winners(state), shared=shared, vps=[p.vp for p in state.players],
                echoes=st.echoes, stolen=st.stolen, fizzled=st.fizzled,
                manip_fizzled=st.manip_fizzled, active_captures=st.active_captures, sheets=st.sheets,
                actions=dict(st.actions), impact=impact,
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
    impact = Counter()
    shared = {r: 0 for r in TIE_BREAKS}
    for res in results:
        for r, v in res["shared"].items():
            shared[r] += v
        active += res["active_captures"]
        impact.update(res["impact"])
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
        n=num_players, games=games, tie_break=config.tie_break, seat_wins=seat_wins, bot_wins=bot_wins, bot_seats=bot_seats,
        scores=scores, margins=margins, echoes=echoes, stolen=stolen, fizzled=fizzled, impact=impact,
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
    a = r["actions"]
    out.append(f"Shared wins after tie-break: {100 * r['shared'][r['tie_break']] / g:.1f}% ({r['tie_break']})")
    if a.get("load"):
        count = g * n
        patches = sum(a.get(k, 0) for k in ("xor", "xchg", "mov", "nop"))
        out.append(f"Programs/player {r['sheets'] / count:.2f}, deliveries/player {r['echoes'] / count:.2f}, "
                   f"from another address {100*r['stolen']/r['echoes']:.1f}%, "
                   f"applied {100*a.get('execute', 0)/r['echoes']:.1f}%")
        out.append("Patch mix: " + "  ".join(f"{k.upper()} {100*a.get(k,0)/patches:.1f}%"
                                               for k in ("xor", "xchg", "mov", "nop")))
        impact = r["impact"]
        out.append(f"Compared with NOP: changed deliveries {100*impact['changed']/patches:.1f}%, "
                   f"made own exact match {100*impact['repair']/patches:.1f}%, "
                   f"denied a rival exact match {100*impact['deny']/patches:.1f}% of patches")
        return "\n".join(out)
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
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--race", action="store_true", help="Race Condition v1")
    mode.add_argument("--v2", action="store_true", help="Race Condition v2")
    mode.add_argument("--compare", action="store_true", help="run both editions with the same seed schedule")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a GameConfig field")
    args = ap.parse_args(argv)

    presets = {"v1": race_condition, "v2": race_v2}
    if not args.compare:
        presets = {"v2": race_v2} if args.v2 else {"v1": race_condition} if args.race else {"classic": GameConfig}
    for n in (int(x) for x in args.players.split(",")):
        seats = args.seats.split(",") if args.seats else ["greedy"] * n
        if len(seats) != n:
            raise SystemExit(f"--seats needs {n} names for {n} players")
        for label, preset in presets.items():
            config = replace(preset(), **parse_overrides(args.set))
            if args.echo_to_owner:
                config = replace(config, echo_to_owner=True)
            t0 = time.perf_counter()
            r = run(n, args.games, seats, config, args.seed, args.workers)
            print(label, report(r))
            print(f"({time.perf_counter() - t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
