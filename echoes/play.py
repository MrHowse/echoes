"""Play in the terminal, hot-seat, against bots, or both.

  python -m echoes.play --seats human,greedy,greedy,greedy
  python -m echoes.play --seats human,human,greedy --seed 7
"""

from __future__ import annotations

import argparse
import random
from dataclasses import replace

from .bots import make_bot
from .cards import MANIPULATIONS, TARGETS_NEEDED
from .config import GameConfig
from .engine import Action, claimant, legal_actions, step, winners
from .state import GameState, new_game


def seat(i: int) -> str:
    return chr(65 + i)


def render(state: GameState, viewer: int | None) -> str:
    cfg = state.config
    L = cfg.track_length
    if state.game_over:
        lines = ["\n==== Game over ===="]
    else:
        lines = [f"\n==== Round {state.round}/{cfg.rounds} - turn {state.turn_in_round + 1}"
                 f" - order {' '.join(seat(i) for i in state.order)} ===="]
    for i, p in enumerate(state.players):
        mark = "  <- to play" if i == state.current and not state.game_over else ""
        lines.append(f"  {seat(i)}: {p.vp:3d} VP  cubes {p.supply} (reserve {p.reserve})  hand {len(p.hand)}{mark}")
    lines.append("  Echo Track (right-hand slot echoes at the end of this round):")
    labels = ["Incoming"] + [f"Slot {s}" + (" [ECHOES]" if s == L else "") for s in range(1, L + 1)]
    for s, slot in enumerate(state.slots):
        lines.append(f"   {labels[s]}:")
        if not slot:
            lines.append("      (empty)")
        for tc in slot:
            cubes = " ".join(f"{seat(i)}{n}" for i, n in enumerate(tc.cubes) if n) or "no cubes"
            who = claimant(tc, state)
            lead = f"-> {seat(who)}" if who is not None else "-> tied, fizzles"
            lines.append(f"      [{tc.card:2d}] {state.name(tc.card):<14} owner {seat(tc.owner)}  {cubes:<14} {lead}")
    if state.pending:
        lines.append("  Pending at round end (in order):")
        for pm in state.pending:
            lines.append(f"      {seat(pm.seat)}: {state.table[pm.card].name} -> "
                         + ", ".join(state.name(t) for t in pm.targets))
    if viewer is not None:
        lines.append(f"  Your hand ({seat(viewer)}):")
        for c in state.players[viewer].hand:
            lines.append(f"      [{c:2d}] {state.table[c].describe()}")
    return "\n".join(lines)


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().lower()
    except EOFError:
        raise SystemExit("\nbye")


def human_turn(state: GameState) -> Action:
    legal = legal_actions(state)
    me = state.players[state.current]
    hand_ids = set(me.hand)
    print("\nCommands:  p <card#> [target# ...]   play a card (targets are track card numbers)")
    print("           d                          draw", state.config.draw_count)
    print("           c <target#> [target#]      commit cubes (repeat a number to stack)")
    if state.config.turn_structure == "hold":
        print("           x                          pass (you may act again if anyone acts after you)")
    print("           r                          card reference      q  quit")
    while True:
        words = ask(f"{seat(state.current)}> ").split()
        if not words:
            continue
        cmd, nums = words[0], words[1:]
        try:
            ids = tuple(int(x) for x in nums)
        except ValueError:
            print("  numbers please")
            continue
        if cmd == "q":
            raise SystemExit("bye")
        if cmd == "r":
            for ct in state.config.deck:
                print("   ", ct.describe(), f"(x{ct.count})")
            continue
        if cmd == "d":
            want = Action("draw")
        elif cmd == "x":
            want = Action("pass")
        elif cmd == "c":
            want = Action("commit", None, tuple(sorted(ids)))
        elif cmd == "p" and ids:
            card, targets = ids[0], ids[1:]
            if card not in hand_ids:
                print("  that card is not in your hand")
                continue
            kind = state.table[card].kind
            if kind in MANIPULATIONS and len(targets) != TARGETS_NEEDED[kind]:
                print(f"  {state.table[card].name} needs {TARGETS_NEEDED[kind]} target(s)")
                continue
            # legal_actions lists one copy per card type; match on type.
            name = state.table[card].name
            match = [a for a in legal if a.kind == "play" and state.table[a.card].name == name
                     and tuple(sorted(a.targets)) == tuple(sorted(targets))]
            if match:
                return Action("play", card, match[0].targets)
            print("  not a legal play (check targets / cubes)")
            continue
        else:
            print("  unknown command")
            continue
        if any(a.kind == want.kind and tuple(sorted(a.targets)) == want.targets for a in legal):
            return want
        print("  not legal right now")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Play Contested Echoes in the terminal")
    ap.add_argument("--seats", default="human,greedy,greedy,greedy")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--echo-to-owner", action="store_true")
    args = ap.parse_args(argv)
    seats = args.seats.split(",")
    config = replace(GameConfig(), echo_to_owner=args.echo_to_owner)
    state = new_game(len(seats), config, seed=args.seed)
    bots = {i: make_bot(n) for i, n in enumerate(seats) if n != "human"}
    humans = [i for i, n in enumerate(seats) if n == "human"]
    rng = random.Random(args.seed)
    shown = 0
    last_human = None
    while not state.game_over:
        cur = state.current
        if cur in bots:
            step(state, bots[cur].choose(state.determinize(cur, rng), cur, rng))
            continue
        for line in state.log[shown:]:
            print(line)
        shown = len(state.log)
        if len(humans) > 1 and last_human is not None and last_human != cur:
            ask(f"\n--- Pass to player {seat(cur)} and press Enter ---")
            print("\n" * 40)
        last_human = cur
        print(render(state, cur))
        step(state, human_turn(state))
    for line in state.log[shown:]:
        print(line)
    print(render(state, None))
    print("Winner(s):", ", ".join(seat(i) for i in winners(state)))


if __name__ == "__main__":
    main()
