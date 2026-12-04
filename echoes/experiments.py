"""Dec 2026 "more strategy, less guarding" experiments: compare rule variants on what a game
gives each player to do.

    python -m echoes.experiments --games 400 --skill-games 100

For each variant and player count:
  * Greedy-bot games (all seats greedy): what turns are spent on, how often locks guard your own
    card or contest someone else's, programs, hijacks, KILLs, scores, lead changes, seat balance.
  * Skill games (one Monte Carlo bot against greedy bots, its seat rotating): how often the
    stronger bot wins. More room for skill = more strategy that pays off. Fair share = 100/n %.

Bots are not people: these numbers show what the rules make possible and rewarding, not what
players will enjoy. The variants are switches in echoes/config.py (Python engine only).
"""

from __future__ import annotations

import argparse
import random
import statistics as st
from multiprocessing import Pool

from .bots import make_bot
from .config import race_condition
from .engine import step, winners
from .state import new_game

def _stronger_deck():
    """Variant C: the same instructions, each worth more (not new kinds of effect)."""
    from dataclasses import replace
    from .cards import RACE_DECK, Effect
    boost = {"ADD": Effect(vp=2), "FORK": Effect(cubes=2), "FETCH": Effect(draw=2)}
    return tuple(replace(ct, now=boost[ct.name]) if ct.name in boost else ct for ct in RACE_DECK)


VARIANTS: dict[str, dict] = {
    "base": {},
    "1 load/fetch + lock": dict(bonus_lock="any"),
    "2 two programs": dict(programs_held=2),
    "3a fetch + swap program": dict(fetch_swap=True),
    "3b fetch + lock": dict(bonus_lock="fetch"),
    "4 eight rounds": dict(rounds=8),
    "1+2": dict(bonus_lock="any", programs_held=2),
    "A hijack +2 VP to owner": dict(hijack_consolation=2),
    "B secret locks (3/round)": dict(secret_locks=3),
    "C stronger instructions": dict(deck=_stronger_deck(), rally_cubes=3, sabotage_strength=3),
}


def run_game(job: tuple[str, int, int, int | None]) -> dict:
    """One game. mc_seat None = all greedy; otherwise that seat is the Monte Carlo bot."""
    variant, n, seed, mc_seat = job
    s = new_game(n, race_condition(**VARIANTS[variant]), seed=seed, keep_log=False)
    bots = [make_bot("mcfast" if i == mc_seat else "greedy") for i in range(n)]
    rng = random.Random(seed * 31 + 7)
    leader, changes = None, 0
    while not s.game_over:
        seat = s.current
        step(s, bots[seat].choose(s.determinize(seat, rng), seat, rng))
        vps = [p.vp for p in s.players]
        top = max(vps)
        if vps.count(top) == 1 and top > 0:
            now = vps.index(top)
            if leader is not None and now != leader:
                changes += 1
            leader = now
    win = winners(s)
    per = s.stats.per_seat
    vps = sorted((p.vp for p in s.players), reverse=True)
    return dict(variant=variant, n=n, mc_seat=mc_seat, win=win, per=per,
                programs=[p.programs for p in s.players], kills=s.stats.by_type["KILL"][0],
                top=vps[0], margin=vps[0] - vps[1], changes=changes)


def summarise(rows: list[dict], skill: list[dict], n: int) -> dict:
    per = [p for r in rows for p in r["per"]]
    tot = lambda k: sum(p[k] for p in per)                        # noqa: E731
    turns = tot("loads") + tot("fetches") + tot("placements")
    locks = tot("guard_locks") + tot("contest_locks")
    seat_wins = [0.0] * n
    for r in rows:
        for i in r["win"]:
            seat_wins[i] += 1 / len(r["win"])
    seat_pct = [100 * w / len(rows) for w in seat_wins]
    mc_wins = sum((1 / len(r["win"])) if r["mc_seat"] in r["win"] else 0 for r in skill)
    players = len(per)
    return {
        "turns": turns / players,
        "decisions": (turns + tot("captures")) / players,
        "load %": 100 * tot("loads") / turns,
        "fetch %": 100 * tot("fetches") / turns,
        "locks %": 100 * tot("placements") / turns,
        "locks placed": locks / players,
        "guard %": 100 * tot("guard_locks") / max(1, locks),
        "captures": tot("captures") / players,
        "execute %": 100 * tot("executes") / max(1, tot("captures")),
        "hijacks": tot("hijacks") / players,
        "programs": st.mean(x for r in rows for x in r["programs"]),
        "KILLs": st.mean(r["kills"] for r in rows) / n,
        "winning VP": st.mean(r["top"] for r in rows),
        "margin": st.mean(r["margin"] for r in rows),
        "lead changes": st.mean(r["changes"] for r in rows),
        "seat spread": max(seat_pct) - min(seat_pct),
        "skill win %": 100 * mc_wins / len(skill) if skill else float("nan"),
        "fair %": 100 / n,
    }


ROWS = [  # label, key, format
    ("turns per player", "turns", "{:.0f}"),
    ("decisions per player (turns + captures)", "decisions", "{:.1f}"),
    ("turns: load / fetch / place locks", None, None),
    ("locks placed per player", "locks placed", "{:.1f}"),
    ("...on your own cards (guarding)", "guard %", "{:.0f}%"),
    ("captures per player", "captures", "{:.1f}"),
    ("...executed (not banked)", "execute %", "{:.0f}%"),
    ("hijacks per player", "hijacks", "{:.1f}"),
    ("programs per player", "programs", "{:.2f}"),
    ("KILLs played per player", "KILLs", "{:.1f}"),
    ("winning score / margin", None, None),
    ("lead changes per game", "lead changes", "{:.1f}"),
    ("seat win spread (best - worst seat)", "seat spread", "{:.0f} pts"),
    ("stronger bot wins (fair share)", None, None),
]


def table(results: dict[str, dict], n: int, games: int, skill_games: int) -> str:
    names = list(results)
    out = [f"\n### {n} players ({games} greedy games, {skill_games} skill games per variant)\n",
           "| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for label, key, fmt in ROWS:
        cells = []
        for v in names:
            r = results[v]
            if label.startswith("turns:"):
                cells.append(f"{r['load %']:.0f} / {r['fetch %']:.0f} / {r['locks %']:.0f}%")
            elif label.startswith("winning"):
                cells.append(f"{r['winning VP']:.1f} / {r['margin']:.1f}")
            elif label.startswith("stronger"):
                cells.append(f"{r['skill win %']:.0f}% ({r['fair %']:.0f}%)")
            else:
                cells.append(fmt.format(r[key]))
        out.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--games", type=int, default=400, help="greedy games per variant and player count")
    ap.add_argument("--skill-games", type=int, default=100, help="Monte Carlo vs greedy games per variant and player count")
    ap.add_argument("--players", default="3,4")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--variants", default="", help="comma-separated variant names (default: all)")
    args = ap.parse_args(argv)
    counts = [int(x) for x in args.players.split(",")]
    names = [v.strip() for v in args.variants.split(",") if v.strip()] or list(VARIANTS)
    jobs = [(v, n, 10_000 + g, None) for v in names for n in counts for g in range(args.games)]
    jobs += [(v, n, 50_000 + g, g % n) for v in names for n in counts for g in range(args.skill_games)]
    with Pool(args.workers) as pool:
        done = pool.map(run_game, jobs, chunksize=4)
    for n in counts:
        res = {v: summarise([r for r in done if r["variant"] == v and r["n"] == n and r["mc_seat"] is None],
                            [r for r in done if r["variant"] == v and r["n"] == n and r["mc_seat"] is not None], n)
               for v in names}
        print(table(res, n, args.games, args.skill_games))


if __name__ == "__main__":
    main()
