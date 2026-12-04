"""Mine bot games for strategy evidence (winners vs the rest).

  python -m echoes.strategy_stats 4 300 mcfast
"""
import random
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from .bots import make_bot, play_game
from .config import race_condition
from .engine import winners
from .state import new_game

N_PLAYERS = int(sys.argv[1]) if len(sys.argv) > 1 else 4
GAMES = int(sys.argv[2]) if len(sys.argv) > 2 else 200
BOT = sys.argv[3] if len(sys.argv) > 3 else "mcfast"


def one(seed):
    s = new_game(N_PLAYERS, race_condition(), seed=seed, keep_log=True)
    play_game(s, [make_bot(BOT) for _ in range(N_PLAYERS)], random.Random(seed + 99))
    per = [Counter() for _ in range(N_PLAYERS)]
    for line in s.log:
        m = re.match(r"R\d+ (\w): (play|commit|draw|execute|bank)( (\w+)#)?", line)
        if m:
            i = ord(m.group(1)) - 65
            kind = m.group(2)
            per[i][kind] += 1
            if kind == "play":
                per[i]["play_" + m.group(4)] += 1
                if m.group(4) == "ADD":
                    per[i]["vp_add"] += 1
            continue
        m = re.match(r"  ECHO \S+ -> (\w)( \(stolen from (\w)\))?", line)
        if m:
            i = ord(m.group(1)) - 65
            per[i]["captures"] += 1
            if m.group(3):
                per[i]["hijacks"] += 1
                per[ord(m.group(3)) - 65]["hijacked"] += 1
            continue
        if "tied, fizzles" in line:
            continue
        m = re.match(r"  (\w) banks \w: \+(\d+) VP", line)
        if m:
            per[ord(m.group(1)) - 65]["vp_bank"] += int(m.group(2))
            continue
        m = re.match(r"  (\w) completes program \w -> \w: \+(\d+) VP", line)
        if m:
            per[ord(m.group(1)) - 65]["vp_prog"] += int(m.group(2))
            continue
    w = winners(s)
    out = []
    for i, p in enumerate(s.players):
        c = per[i]
        c["vp"] = p.vp
        c["programs"] = p.programs
        c["supply_end"] = p.supply
        out.append((i in w and len(w) == 1, dict(c)))
    return out


def main():
    with ProcessPoolExecutor() as ex:
        games = list(ex.map(one, range(1000, 1000 + GAMES), chunksize=4))
    rows = [r for g in games for r in g]
    keys = ["vp", "vp_bank", "vp_prog", "vp_add", "programs", "captures", "hijacks", "hijacked",
            "execute", "bank", "play", "commit", "draw", "supply_end",
            "play_ADD", "play_FORK", "play_FETCH", "play_LOCK", "play_NOP", "play_JMP", "play_XCHG",
            "play_KILL", "play_DATA"]
    print(f"{N_PLAYERS}p, {GAMES} games, bot={BOT}. Per-player averages.")
    print(f"{'stat':<12}{'winners':>9}{'others':>9}")
    for k in keys:
        wv = [c.get(k, 0) for won, c in rows if won]
        ov = [c.get(k, 0) for won, c in rows if not won]
        print(f"{k:<12}{sum(wv) / len(wv):9.2f}{sum(ov) / len(ov):9.2f}")
    # win rate by programs completed
    by = defaultdict(lambda: [0, 0])
    for won, c in rows:
        by[c.get("programs", 0)][0] += won
        by[c.get("programs", 0)][1] += 1
    print("\nprograms  players  win%")
    for k in sorted(by):
        w, n = by[k]
        print(f"{k:>8}{n:>9}{100 * w / n:>7.1f}")
    # win rate by hijacks made
    hb = defaultdict(lambda: [0, 0])
    for won, c in rows:
        h = min(c.get("hijacks", 0), 4)
        hb[h][0] += won
        hb[h][1] += 1
    print("\nhijacks  players  win%  (4 = 4+)")
    for k in sorted(hb):
        w, n = hb[k]
        print(f"{k:>7}{n:>9}{100 * w / n:>7.1f}")
    # execute share overall
    ex_ = sum(c.get("execute", 0) for _, c in rows)
    bk = sum(c.get("bank", 0) for _, c in rows)
    print(f"\nexecute share of decisions: {100 * ex_ / max(1, ex_ + bk):.1f}%")


if __name__ == "__main__":
    main()
