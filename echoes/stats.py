"""Statistics from finished online games: player records, the leaderboard, design analytics
and exports. Pure data; the pages that show it are in echoes/pages.py.

A record is built from a game's replayed state, so stats need no separate bookkeeping and
are always consistent with the saved move lists. Per-seat counters come from
`state.stats.per_seat` (see SEAT_STATS in echoes/state.py).
"""

from __future__ import annotations

import csv
import io
import statistics
from collections import Counter, defaultdict

from .engine import rank_key, winners
from .state import SEAT_STATS


def game_record(g, names: dict[int, str]) -> dict | None:
    """One finished game as plain data, or None while it is still being played."""
    s = g.state
    if not s.game_over:
        return None
    win = set(winners(s))
    keys = [rank_key(s.config.tie_break, p.vp, p.programs, p.supply, p.program_rounds) for p in s.players]
    per = s.stats.per_seat or [dict.fromkeys(SEAT_STATS, 0) for _ in s.players]
    seats = []
    for i, (seat, p) in enumerate(zip(g.seats, s.players)):
        uid = seat.get("user")
        seats.append(dict(seat=chr(65 + i), kind=seat["kind"], name=seat.get("name") or "", user_id=uid,
                          user=names.get(uid) if uid else None, vp=p.vp, programs=p.programs,
                          locks_left=p.supply, win=i in win, shared=len(win) > 1,
                          place=1 + sum(k > keys[i] for k in keys), **per[i]))
    st = s.stats
    return dict(id=g.id, preset=g.preset, rules=g.rules, modules=list(s.config.modules), build=g.build,
                standard=not g.overrides,
                created=g.created, finished=g.finished, n=s.num_players, turns=len(g.history),
                minutes=round((g.finished - g.created) / 60, 1) if g.finished else None,
                humans=sum(x["kind"] == "human" for x in g.seats),
                echoes=st.echoes, hijacked=st.stolen, lost=st.fizzled,
                cards={k: dict(played=v[0], hijacked=v[2]) for k, v in st.by_type.items()},
                seats=seats)


def records(games, names: dict[int, str]) -> list[dict]:
    out = [r for r in (game_record(g, names) for g in games) if r]
    return sorted(out, key=lambda r: r["finished"] or r["created"])


def rules_versions(recs: list[dict]) -> list[str]:
    return sorted({r["rules"] for r in recs if r["preset"] in ("race", "race2")})


# ---- people -------------------------------------------------------------------------

def leaderboard(recs: list[dict]) -> list[dict]:
    """Per account. A shared win counts as a win (and is also counted separately)."""
    acc: dict[int, dict] = {}
    for r in recs:
        for x in r["seats"]:
            uid = x["user_id"]
            if not uid:
                continue
            a = acc.setdefault(uid, dict(user=x["user"], games=0, wins=0, shared=0, vp=0, programs=0, hijacks=0,
                                         vs_humans=0))
            a["games"] += 1
            a["wins"] += x["win"]
            a["shared"] += x["win"] and x["shared"]
            a["vp"] += x["vp"]
            a["programs"] += x["programs"]
            a["hijacks"] += x["hijacks"]
            a["vs_humans"] += r["humans"] > 1
    rows = []
    for a in acc.values():
        g = a["games"]
        rows.append(dict(user=a["user"], games=g, wins=a["wins"], shared=a["shared"],
                         win_pct=round(100 * a["wins"] / g), avg_vp=round(a["vp"] / g, 1),
                         programs=round(a["programs"] / g, 2), hijacks=round(a["hijacks"] / g, 2),
                         vs_humans=a["vs_humans"]))
    return sorted(rows, key=lambda a: (-a["wins"], -a["win_pct"], -a["avg_vp"], a["user"].lower()))


def history(recs: list[dict], uid: int) -> list[dict]:
    """A player's finished games, newest first."""
    out = []
    for r in reversed(recs):
        mine = [x for x in r["seats"] if x["user_id"] == uid]
        for x in mine:
            out.append(dict(game=r["id"], finished=r["finished"], n=r["n"], rules=r["rules"], seat=x["seat"],
                            vp=x["vp"], programs=x["programs"], place=x["place"], win=x["win"], shared=x["shared"],
                            hijacks=x["hijacks"], opponents=[o["user"] or o["name"] or o["kind"] for o in r["seats"]
                                                             if o is not x]))
    return out


# ---- design analytics ------------------------------------------------------------------

def _mean(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 2) if xs else None


def design(recs: list[dict], surveys: list[dict], rules: str | None = None) -> dict:
    """Everything the designer page shows, for Race Condition games (optionally one rules version)."""
    rs = [r for r in recs if r["preset"] in ("race", "race2") and (rules is None or r["rules"] == rules)]
    sv = [s for s in surveys if rules is None or s.get("rules") == rules]
    out: dict = dict(games=len(rs), rules=rules, by_n=dict(sorted(Counter(r["n"] for r in rs).items())))
    if not rs:
        out.update(seat_wins={}, kinds=[], cards=[], summary={}, actions=[], patches=[], survey=survey_summary(sv))
        return out

    # Seat position: share of wins (a shared win split between the winners).
    seat_wins: dict[int, dict] = {}
    for n in sorted(out["by_n"]):
        games = [r for r in rs if r["n"] == n]
        wins = [0.0] * n
        for r in games:
            w = [i for i, x in enumerate(r["seats"]) if x["win"]]
            for i in w:
                wins[i] += 1 / len(w)
        seat_wins[n] = dict(games=len(games), pct=[round(100 * x / len(games)) for x in wins], fair=round(100 / n))
    out["seat_wins"] = seat_wins

    # Humans and each bot: how they do, in games where that kind is not alone.
    kinds = defaultdict(lambda: dict(seats=0, wins=0.0, vp=[], programs=[], hijacks=[]))
    for r in rs:
        w = [x for x in r["seats"] if x["win"]]
        for x in r["seats"]:
            k = kinds[x["kind"]]
            k["seats"] += 1
            k["wins"] += (1 / len(w)) if x["win"] else 0
            k["vp"].append(x["vp"])
            k["programs"].append(x["programs"])
            k["hijacks"].append(x["hijacks"])
    out["kinds"] = [dict(kind=k, seats=v["seats"], win_pct=round(100 * v["wins"] / v["seats"]),
                         avg_vp=_mean(v["vp"]), programs=_mean(v["programs"]), hijacks=_mean(v["hijacks"]))
                    for k, v in sorted(kinds.items(), key=lambda kv: (kv[0] != "human", kv[0]))]

    # Cards: how often each type is loaded and how often its data is hijacked.
    played, hij, games_with_card = Counter(), Counter(), Counter()
    for r in rs:
        for name, c in r["cards"].items():
            if r["preset"] == "race2" and name != "LOAD":
                continue  # instructions have no data to capture, reported under patches
            games_with_card[name] += 1
            played[name] += c["played"]
            hij[name] += c["hijacked"]
    out["cards"] = [dict(card=k, per_game=round(played[k] / games_with_card[k], 2),
                         hijack_pct=round(100 * hij[k] / played[k]) if played[k] else None) for k in played]

    # Turns: what humans and bots spend them on (the "is placing locks dull?" question).
    acts, patches = defaultdict(Counter), defaultdict(Counter)
    for r in rs:
        for x in r["seats"]:
            who = "human" if x["kind"] == "human" else "bots"
            if r["preset"] == "race2":
                for k in ("xor", "xchg", "mov", "nop"):
                    patches[who][k] += x[k]
                continue
            for k in ("loads", "fetches", "placements"):
                acts[who][k] += x[k]
    out["actions"] = [dict(who=who, **{k: round(100 * c[k] / max(1, sum(c.values()))) for k in ("loads", "fetches", "placements")})
                      for who, c in sorted(acts.items())]
    out["patches"] = [dict(who=who, **{k: round(100 * c[k] / max(1, sum(c.values()))) for k in c})
                      for who, c in sorted(patches.items())]

    margins, wvp, programs, shared = [], [], [], 0
    for r in rs:
        vps = sorted((x["vp"] for x in r["seats"]), reverse=True)
        margins.append(vps[0] - vps[1])
        wvp.append(vps[0])
        programs.extend(x["programs"] for x in r["seats"])
        shared += any(x["shared"] for x in r["seats"])
    echoes = sum(r["echoes"] for r in rs) or 1
    timed = [r["minutes"] for r in rs if r["minutes"] is not None]
    out["summary"] = dict(
        winning_vp=_mean(wvp), margin=_mean(margins), level_on_vp_pct=round(100 * sum(m == 0 for m in margins) / len(rs)),
        shared_win_pct=round(100 * shared / len(rs)), programs_per_player=_mean(programs),
        hijack_pct=round(100 * sum(r["hijacked"] for r in rs) / echoes),
        lost_pct=round(100 * sum(r["lost"] for r in rs) / echoes),
        turns=_mean(r["turns"] for r in rs),
        median_minutes=round(statistics.median(timed), 1) if timed else None)
    out["survey"] = survey_summary(sv)
    return out


def survey_summary(sv: list[dict]) -> dict:
    return dict(answers=len(sv), fun=_mean(s["fun"] for s in sv), clarity=_mean(s["clarity"] for s in sv),
                length=dict(Counter(s["length"] for s in sv if s["length"])),
                again=dict(Counter(s["again"] for s in sv if s["again"])),
                comments=[dict(game=s["game"], seat=chr(65 + s["seat"]), user=s.get("user"), rules=s.get("rules"),
                               confusing=s["confusing"], comments=s["comments"])
                          for s in reversed(sv) if s["confusing"] or s["comments"]][:30])


# ---- exports ------------------------------------------------------------------------------

SEAT_COLUMNS = ["game", "rules", "modules", "build", "standard_settings", "finished", "players", "humans", "turns", "minutes",
                "seat", "kind", "name", "user", "vp", "programs", "locks_left", "place", "win", "shared_win", *SEAT_STATS]


def seats_csv(recs: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SEAT_COLUMNS)
    for r in recs:
        for x in r["seats"]:
            w.writerow([r["id"], r["rules"], "+".join(r["modules"]), r["build"], int(r["standard"]), r["finished"], r["n"], r["humans"],
                        r["turns"], r["minutes"], x["seat"], x["kind"], x["name"], x["user"] or "", x["vp"],
                        x["programs"], x["locks_left"], x["place"], int(x["win"]), int(x["shared"]),
                        *(x[k] for k in SEAT_STATS)])
    return buf.getvalue()


SURVEY_COLUMNS = ["game", "seat", "user", "rules", "fun", "clarity", "length", "again", "confusing", "comments",
                  "created", "updated"]


def surveys_csv(sv: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SURVEY_COLUMNS)
    for s in sv:
        w.writerow([s["game"], chr(65 + s["seat"]), s.get("user") or "", *(s[k] if s[k] is not None else ""
                                                                           for k in SURVEY_COLUMNS[3:])])
    return buf.getvalue()


def games_json(games, recs: list[dict]) -> list[dict]:
    """Finished games with everything needed to replay them in the engine: preset, settings,
    seed and every move. Unfinished games are left out, so no hidden card is ever exported."""
    by_id = {g.id: g for g in games}
    out = []
    for r in recs:
        g = by_id[r["id"]]
        out.append(dict(r, overrides=g.overrides, seed=g.seed,
                        history=[[a.kind, a.card, list(a.targets)] for a in g.history]))
    return out
