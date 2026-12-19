"""Rules engine: legal_actions(state) and step(state, action).

Round structure (v0):
  1. PLAY PHASE - starting with the start seat, players take turns around the
     table, `turns_per_round` turns each. On a turn, do ONE of:
       * Play a card: its NOW effect happens; the card goes to Incoming with
         one of your cubes on it. Manipulation cards (delay/rush/swap/sabotage)
         name their targets now, face up, but take effect at round end.
       * Draw: draw `draw_count` cards (up to the hand limit).
       * Commit: place up to `commit_cubes` cubes from your supply on any
         cards on the track or in Incoming.
  2. RESOLUTION - (a) manipulations resolve in the order they were played;
     (b) cards in the last slot ECHO; (c) the track shifts one slot and
     Incoming becomes slot 1.
  3. The start seat moves one to the left.

Every rule here must stay executable by people with cards and cubes.

Race Condition's moments of play (named in the printed rulebook, used by card text, and the
places an expansion hooks in; see docs/EXPANSIONS.md):
  start_of_round  _start_round: the scheduler sets the turn order
  your_turn       step: load (play), fetch (draw) or place locks (commit)
  when_loaded     CardRule.on_play, after the card's NOW effect
  end_of_turn     _cpu_tick -> resolve_manipulations: CardRule.resolve for cards that wait
  execute         _cpu_tick: stack[0] leaves the stack
  capture         _echo_card: claimant() takes the data
  decide          _decide: execute or bank
  program_done    _decide: the register equals the program's output
  end_of_round    _end_round
  game_end        _end_game -> _finalize: the final flush, then winners()
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, combinations_with_replacement
from typing import Callable

from .cards import KINDS, TARGETS_NEEDED, Effect, bits
from .state import GameState, Pending, TrackCard


@dataclass(frozen=True)
class Action:
    kind: str                       # V2 also uses load, xor, xchg, mov, nop, discard
    card: int | None = None         # physical card used, if any
    targets: tuple[int, ...] = ()   # memory addresses in v2, card IDs otherwise
    extra: tuple[int, ...] = ()     # experiment bonus_lock: a lock placed with a load or fetch
    swap: bool = False              # experiment fetch_swap: this fetch also swaps your program

    def describe(self, state: GameState) -> str:
        if state.config.cpu_cycle == "stack":
            return stack_instruction(state, state.current, self)
        more = "".join(f" + lock on {state.name(c)}" for c in self.extra) + (" + new program" if self.swap else "")
        if self.kind == "play":
            assert self.card is not None
            t = ", ".join(state.name(c) for c in self.targets)
            return f"play {state.name(self.card)}" + (f" -> {t}" if t else "") + more
        if self.kind == "draw":
            return "draw" + more
        if self.kind == "commit":
            return "commit cubes on " + ", ".join(state.name(c) for c in self.targets)
        if self.kind == "bid":
            return "places locks in secret"          # the targets stay hidden until the reveal
        if self.kind in ("execute", "bank"):
            assert self.card is not None
            return f"{self.kind} {state.name(self.card)}"
        return self.kind


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------

def claimant(tc: TrackCard, state: GameState) -> int | None:
    """Who an echo would pay right now. None = it fizzles."""
    cfg = state.config
    if cfg.echo_to_owner:
        return tc.owner
    best = max(tc.cubes)
    if best == 0:
        return tc.owner
    leaders = [i for i, c in enumerate(tc.cubes) if c == best]
    if len(leaders) == 1:
        return leaders[0]
    if tc.owner in leaders:
        return tc.owner
    if cfg.tie_rule == "owner_then_seat":
        n = state.num_players
        return min(leaders, key=lambda i: (i - tc.owner) % n)
    return None


def _placements(cards: list[int], k: int) -> list[tuple[int, ...]]:
    """All ways to put 1..k cubes on the given cards (order irrelevant)."""
    out: list[tuple[int, ...]] = []
    for n in range(1, k + 1):
        out.extend(combinations_with_replacement(cards, n))
    return out


def _is_locked_position(cfg, slot: int, index: int) -> bool:
    if cfg.cpu_cycle == "turn":
        return slot == 0 and index == 0      # the front of the program stack
    return slot == cfg.track_length


def legal_actions(state: GameState) -> list[Action]:
    if state.game_over:
        return []
    if state.config.cpu_cycle == "stack":
        return _stack_actions(state)
    if state.decisions:
        seat, card = state.decisions[0]
        return [Action("execute", card), Action("bank", card)]
    cfg = state.config
    seat = state.current
    me = state.players[seat]
    on_track = [tc.card for tc in state.track_cards()]
    open_cards = _open_cards(state)
    if state.bidding:                   # experiment secret_locks: round-start placement
        return [Action("bid")] + [Action("bid", None, p)
                                  for p in _placements(open_cards, min(cfg.secret_locks, me.supply))]
    actions: list[Action] = []

    seen_types: set[tuple[str, str]] = set()
    for card in me.hand:
        ct = state.table[card]
        # Identical copies give identical options; offer each type once.
        if (ct.name, ct.kind) in seen_types:
            continue
        seen_types.add((ct.name, ct.kind))
        stake = 1 if (cfg.auto_stake and me.supply > 0) else 0
        for targets in CARD_RULES[ct.kind].targets(state, seat, card, open_cards, on_track, stake):
            actions.append(Action("play", card, targets))

    if len(me.hand) < cfg.hand_limit and (state.deck or state.discard):
        actions.append(Action("draw"))

    if me.supply > 0 and open_cards and not cfg.secret_locks:
        for p in _placements(open_cards, min(cfg.commit_cubes, me.supply)):
            actions.append(Action("commit", None, p))

    if cfg.bonus_lock != "off" or cfg.fetch_swap:
        actions = _experiment_actions(state, seat, actions, open_cards)
    if not actions or cfg.turn_structure == "hold":
        actions.append(Action("pass"))
    return actions


def _open_cards(state: GameState) -> list[int]:
    """Cards whose cubes may still change (the echo slot / front card can be frozen)."""
    cfg = state.config
    return [tc.card for s, slot in enumerate(state.slots) for i, tc in enumerate(slot)
            if not (cfg.lock_echo_slot and _is_locked_position(cfg, s, i))]


def _experiment_actions(state: GameState, seat: int, actions: list[Action], open_cards: list[int]) -> list[Action]:
    """Experiments: a load or fetch that also places a lock, and a fetch that swaps your program."""
    cfg = state.config
    me = state.players[seat]
    out: list[Action] = []
    for a in actions:
        variants = [a]
        if cfg.fetch_swap and a.kind == "draw" and state.sheets[seat] is not None and state.sheet_deck:
            variants.append(Action("draw", swap=True))
        out.extend(variants)
        if cfg.bonus_lock == "any" and a.kind == "play" or cfg.bonus_lock != "off" and a.kind == "draw":
            used = (1 if a.kind == "play" and cfg.auto_stake and me.supply > 0 else 0)
            if a.kind == "play" and state.table[a.card].kind == "rally":
                used += len(a.targets)
            if me.supply - used >= 1:
                pool = open_cards + ([a.card] if a.kind == "play" else [])
                for v in variants:
                    out.extend(Action(v.kind, v.card, v.targets, (c,), v.swap) for c in pool)
    return out


# --------------------------------------------------------------------------
# Mutation
# --------------------------------------------------------------------------

def _log(state: GameState, msg: str) -> None:
    if state.keep_log:
        state.log.append(msg)


def _draw(state: GameState, seat: int, n: int) -> int:
    p = state.players[seat]
    drawn = 0
    for _ in range(n):
        if len(p.hand) >= state.config.hand_limit:
            break
        if not state.deck:
            if not state.discard:
                break
            state.deck, state.discard = state.discard, []
            state.rng.shuffle(state.deck)
            _log(state, "  (discard reshuffled into deck)")
        p.hand.append(state.deck.pop())
        drawn += 1
    return drawn


def _apply_effect(state: GameState, seat: int, eff: Effect) -> None:
    p = state.players[seat]
    p.vp += eff.vp
    gained = min(eff.cubes, p.reserve)
    p.reserve -= gained
    p.supply += gained
    if eff.draw:
        _draw(state, seat, eff.draw)


def _place(state: GameState, seat: int, card: int) -> None:
    loc = state.find(card)
    assert loc is not None, f"card {card} is not on the track"
    s, i = loc
    p = state.players[seat]
    assert p.supply > 0
    p.supply -= 1
    tc = state.slots[s][i]
    tc.cubes[seat] += 1
    if state.stats.per_seat:
        state.stats.per_seat[seat]["guard_locks" if tc.owner == seat else "contest_locks"] += 1


def step(state: GameState, action: Action) -> None:
    """Apply one action for the current seat; resolves the round when it ends."""
    if state.game_over:
        raise ValueError("game is over")
    cfg = state.config
    seat = state.current
    me = state.players[seat]
    state.stats.actions[action.kind] = state.stats.actions.get(action.kind, 0) + 1
    _log(state, f"R{state.round} {chr(65 + seat)}: {action.describe(state)}")
    if cfg.cpu_cycle == "stack":
        _stack_step(state, action)
        return
    turn_stat = {"play": "loads", "draw": "fetches", "commit": "placements"}.get(action.kind)
    if turn_stat and state.stats.per_seat:
        state.stats.per_seat[seat][turn_stat] += 1
    if action.kind in ("execute", "bank"):
        _decide(state, action)
        return
    if action.kind == "bid":
        _bid(state, seat, action)
        return
    assert not state.decisions, "a captured card must be executed or banked first"

    if action.kind == "play":
        card = action.card
        assert card is not None and card in me.hand, "card not in hand"
        ct = state.table[card]
        me.hand.remove(card)
        state.stats.by_type[ct.name][0] += 1
        tc = TrackCard(card, seat, [0] * state.num_players)
        if cfg.auto_stake and me.supply > 0:
            me.supply -= 1
            tc.cubes[seat] = 1
        state.slots[0].append(tc)
        _apply_effect(state, seat, ct.now)
        on_play = CARD_RULES[ct.kind].on_play
        if on_play is not None:
            on_play(state, seat, card, action.targets)
    elif action.kind == "draw":
        _draw(state, seat, cfg.draw_count)
    elif action.kind == "commit":
        assert 0 < len(action.targets) <= cfg.commit_cubes
        for t in action.targets:
            _place(state, seat, t)
    elif action.kind != "pass":
        raise ValueError(f"unknown action {action.kind!r}")
    if action.swap:
        old = state.sheets[seat]
        new = state.sheet_deck.pop()
        state.sheets[seat] = new
        state.registers[seat] = new.inp
        _log(state, f"  {chr(65 + seat)} swaps program {old.inp:X} -> {old.out:X} for a new one: register -> {new.inp:X}")
    for t in action.extra:
        _place(state, seat, t)

    if cfg.cpu_cycle == "turn":
        _cpu_tick(state, seat)
    if cfg.turn_structure == "hold":
        _advance_hold(state, seat, acted=action.kind != "pass")
        return
    state.turn_in_round += 1
    if state.turn_in_round >= cfg.turns_per_round * state.num_players:
        _end_round(state)


def _bid(state: GameState, seat: int, action: Action) -> None:
    """Experiment secret_locks: one player's secret placement; all are revealed after the last."""
    assert state.bidding and state.bidding[0] == seat and len(action.targets) <= state.config.secret_locks
    for t in action.targets:
        _place(state, seat, t)
        state.bids.append((seat, t))
    state.bidding.pop(0)
    if not state.bidding:
        parts = []
        for i in state.order:
            mine = [state.name(c) for s2, c in state.bids if s2 == i]
            parts.append(f"{chr(65 + i)} " + (", ".join(mine) if mine else "none"))
        _log(state, "  secret locks revealed: " + "; ".join(parts))
        state.bids = []


def _advance_hold(state: GameState, seat: int, acted: bool) -> None:
    """Hold structure: acting spends a token and re-opens the round for
    everyone; the round ends once every player who still has tokens has
    passed since the last action."""
    n = state.num_players
    if acted:
        state.tokens[seat] -= 1
        state.passed = [False] * n
    else:
        state.passed[seat] = True
    if all(state.passed[i] or state.tokens[i] == 0 for i in range(n)):
        _end_round(state)
        return
    state.turn_in_round += 1
    while state.tokens[state.turn_seat] == 0 or state.passed[state.turn_seat]:
        state.turn_in_round += 1


def _cpu_tick(state: GameState, seat: int) -> None:
    """Turn mode: manipulations resolve, then the front card executes if the
    program stack is at least pipeline_depth long."""
    resolve_manipulations(state)
    queue = state.slots[0]
    if len(queue) >= state.config.pipeline_depth:
        _echo_card(state, queue.pop(0), active=seat)


def resolve_manipulations(state: GameState) -> None:
    """Round-end step (a). Public so bots can preview its effect on a copy."""
    for pm in state.pending:
        locs = [state.find(t) for t in pm.targets]
        if any(loc is None for loc in locs):
            state.stats.manip_fizzled += 1
            _log(state, f"  {state.name(pm.card)} fizzles (target gone)")
            continue
        resolve = CARD_RULES[pm.kind].resolve
        assert resolve is not None, f"{pm.kind} cards do not wait"
        resolve(state, pm, locs)
    state.pending = []


# --------------------------------------------------------------------------
# Card kinds. Each kind of card says, in one CardRule, which targets it may name, what
# happens when it is loaded, and (for cards that wait) what happens at the end of the
# turn. An expansion adds an instruction by adding its kind to cards.KINDS and a rule
# here, plus the same in web/engine.js; the rest of the engine needs no change.
# --------------------------------------------------------------------------

Loc = tuple[int, int]               # (slot, index) of a card on the track / program stack


@dataclass(frozen=True)
class CardRule:
    # targets(state, seat, card, open_cards, on_track, stake): one tuple of target card
    # ids per legal way to play it; [()] = played with no targets, [] = cannot be played.
    # open_cards: cards whose locks may still change; on_track: every card in play;
    # stake: locks the play itself takes from the supply.
    targets: Callable[[GameState, int, int, list[int], list[int], int], list[tuple[int, ...]]]
    # on_play(state, seat, card, targets): after the card's NOW effect, when it is loaded.
    on_play: Callable[[GameState, int, int, tuple[int, ...]], None] | None = None
    # resolve(state, pending, locations): end of turn, for cards that wait (in play order).
    resolve: Callable[[GameState, Pending, list[Loc]], None] | None = None


def _no_targets(state, seat, card, open_cards, on_track, stake):
    return [()]


def _rally_targets(state, seat, card, open_cards, on_track, stake):
    avail = min(state.config.rally_cubes, state.players[seat].supply - stake)
    return [()] + (_placements(open_cards + [card], avail) if avail > 0 else [])


def _rally_play(state, seat, card, targets):
    assert len(targets) <= state.config.rally_cubes
    for t in targets:
        _place(state, seat, t)


def _pick(need: int, open_only: bool = False):
    """Name `need` different cards in play (only cards whose locks may change, if open_only)."""
    def targets(state, seat, card, open_cards, on_track, stake):
        pool = open_cards if open_only else on_track
        return list(combinations(pool, need)) if len(pool) >= need else []
    return targets


def _wait(state, seat, card, targets):
    """Cards that name targets now and act at the end of the turn (or round)."""
    kind = state.table[card].kind
    assert len(targets) == TARGETS_NEEDED[kind]
    assert card not in targets
    state.pending.append(Pending(seat, card, kind, targets))


def _move(state, pm, locs):
    """delay / rush: one place later or earlier in the program stack (or track slot)."""
    later = pm.kind == "delay"
    if state.config.cpu_cycle == "turn":
        # program stack: index 0 executes next; delay = one place later
        q = state.slots[0]
        _, i = locs[0]
        j = min(len(q) - 1, i + 1) if later else max(0, i - 1)
        q.insert(j, q.pop(i))
        _log(state, f"  {state.name(pm.card)}: {state.name(pm.targets[0])} position {i} -> {j}")
        return
    s, i = locs[0]
    new_s = max(0, s - 1) if later else min(state.config.track_length, s + 1)
    if new_s != s:
        tc = state.slots[s].pop(i)
        state.slots[new_s].append(tc)
    _log(state, f"  {state.name(pm.card)}: {state.name(pm.targets[0])} slot {s} -> {new_s}")


def _swap(state, pm, locs):
    (s1, i1), (s2, i2) = locs
    a, b = state.slots[s1][i1], state.slots[s2][i2]
    state.slots[s1][i1], state.slots[s2][i2] = b, a
    _log(state, f"  {state.name(pm.card)}: swapped {state.name(a.card)} and {state.name(b.card)}")


def _sabotage(state, pm, locs):
    """KILL: remove rival locks, most first (ties: the next seat after the player)."""
    s, i = locs[0]
    tc = state.slots[s][i]
    removed = 0
    for _ in range(state.config.sabotage_strength):
        victims = [j for j in range(state.num_players) if j != pm.seat and tc.cubes[j] > 0]
        if not victims:
            break
        v = max(victims, key=lambda j: (tc.cubes[j], -((j - pm.seat) % state.num_players)))
        tc.cubes[v] -= 1
        state.players[v].supply += 1
        removed += 1
    _log(state, f"  {state.name(pm.card)}: removed {removed} cube(s) from {state.name(tc.card)}")


CARD_RULES: dict[str, CardRule] = {
    "plain": CardRule(_no_targets),
    "rally": CardRule(_rally_targets, _rally_play),
    "delay": CardRule(_pick(1), _wait, _move),
    "rush": CardRule(_pick(1), _wait, _move),
    "swap": CardRule(_pick(2), _wait, _swap),
    "sabotage": CardRule(_pick(1, open_only=True), _wait, _sabotage),
}
assert set(CARD_RULES) == set(KINDS), "every card kind in cards.KINDS needs a CardRule"


def _echo_last_slot(state: GameState) -> None:
    L = state.config.track_length
    for tc in state.slots[L]:
        _echo_card(state, tc, active=state.turn_seat)
    state.slots[L] = []


def _echo_card(state: GameState, tc: TrackCard, active: int | None = None) -> None:
    """Resolve one card's echo (the card has already left the track)."""
    ct = state.table[tc.card]
    who = claimant(tc, state)
    state.stats.echoes += 1
    if who is not None and who == active:
        state.stats.active_captures += 1
    ps = state.stats.per_seat
    if who is None:
        state.stats.fizzled += 1
        if ps:
            ps[tc.owner]["lost"] += 1
        _log(state, f"  ECHO {state.name(tc.card)}: tied, fizzles")
    else:
        if ps:
            ps[who]["captures"] += 1
        if who != tc.owner:
            state.stats.stolen += 1
            state.stats.by_type[ct.name][2] += 1
            if ps:
                ps[who]["hijacks"] += 1
                ps[tc.owner]["hijacked"] += 1
            state.players[tc.owner].vp += state.config.hijack_consolation
        state.stats.by_type[ct.name][1] += ct.echo.vp
        _log(state, f"  ECHO {state.name(tc.card)} -> {chr(65 + who)}"
                    f"{' (stolen from ' + chr(65 + tc.owner) + ')' if who != tc.owner else ''}: {ct.echo.describe()}")
    # Cubes go home before the effect, so echoed cubes are usable next round.
    for seat, n in enumerate(tc.cubes):
        state.players[seat].supply += n
    state.discard.append(tc.card)
    if who is not None:
        _apply_effect(state, who, ct.echo)
        if state.config.payload:
            state.decisions.append((who, tc.card))


def _decide(state: GameState, action: Action) -> None:
    """Resolve the oldest captured card: execute it (flip register bits) or
    bank it (score its pips)."""
    seat, card = state.decisions[0]
    assert action.card == card, "decide on the oldest captured card first"
    state.decisions.pop(0)
    who = chr(65 + seat)
    d = state.data[card]
    ps = state.stats.per_seat
    if ps:
        ps[seat]["banks" if action.kind == "bank" else "executes"] += 1
    if action.kind == "bank":
        state.players[seat].vp += bits(d)
        if ps:
            ps[seat]["banked_vp"] += bits(d)
        _log(state, f"  {who} banks {d:X}: +{bits(d)} VP")
    else:
        _execute_value(state, seat, d)
    if state.ending and not state.decisions:
        _finalize(state)


def _execute_value(state: GameState, seat: int, d: int) -> None:
    who = chr(65 + seat)
    before = state.registers[seat]
    state.registers[seat] ^= d
    _log(state, f"  {who} executes {d:X}: register {before:X} -> {state.registers[seat]:X}")
    held = held_programs(state, seat)
    sh = next((h for h in held if state.registers[seat] == h.out), None)
    if sh is not None:
        state.players[seat].vp += sh.bonus
        state.players[seat].programs += 1
        state.players[seat].program_rounds += (state.round,)
        state.stats.sheets += 1
        _log(state, f"  {who} completes program {sh.inp:X} -> {sh.out:X}: +{sh.bonus} VP")
        new = state.sheet_deck.pop() if state.sheet_deck else None
        if sh is state.sheets[seat]:
            state.sheets[seat] = new
        else:
            state.spares[seat].remove(sh)
            if new is not None:
                state.spares[seat].append(new)
        if new is not None and len(held) == 1:
            state.registers[seat] = new.inp
            _log(state, f"  {who} loads a new program: register -> {new.inp:X}")


def held_programs(state: GameState, seat: int) -> list:
    """The programs a seat is working on: one in the base game (experiment: programs_held)."""
    first = [state.sheets[seat]] if state.sheets[seat] is not None else []
    return first + (state.spares[seat] if state.spares else [])


def _shift(state: GameState) -> None:
    L = state.config.track_length
    for s in range(L, 0, -1):
        state.slots[s] = state.slots[s - 1]
    state.slots[0] = []


# Race Condition 2.0. Seats are fixed memory addresses. The scheduler can change
# the order of play without changing the neighbour to whom a seat sends data.
def _stack_actions(s: GameState) -> list[Action]:
    if s.decisions:
        return [Action("execute"), Action("discard")]
    seat = s.current
    hand = s.players[seat].hand
    n = s.num_players
    if s.turn_in_round < n:
        return [Action("load", card) for card in hand]
    actions = []
    for card in hand:
        actions.extend(Action("xor", card, (i,)) for i in range(n))
        if s.table[card].name == "XCHG":
            actions.extend(Action("xchg", card, (i,)) for i in range(n) if i != seat)
        else:
            actions.extend(Action("mov", card, (dst, src)) for dst in range(n) for src in range(n) if dst != src)
        actions.append(Action("nop", card))
    return actions


def stack_instruction(s: GameState, seat: int, op: Action | Pending) -> str:
    def addr(i):
        return f"[{chr(65+i)}]"

    if op.kind == "load":
        return f"LOAD {addr((seat + 1) % s.num_players)}, 0x{s.data[op.card]:X}"
    if op.kind == "xor":
        return f"XOR {addr(op.targets[0])}, 0x{s.data[op.card]:X}"
    if op.kind == "xchg":
        return f"XCHG {addr(seat)}, {addr(op.targets[0])}"
    if op.kind == "mov":
        return f"MOV {addr(op.targets[0])}, {addr(op.targets[1])}"
    if op.kind == "nop":
        return "NOP"
    return f"{op.kind.upper()} 0x{s.decisions[0][1]:X}"


def stack_trace(s: GameState, patch: Action | None = None) -> tuple[list[list[int | None]], list[int]]:
    """Pure CPU preview, also used for execution. Each row follows one instruction.
    Track the original address independently of the value (copies and equal data)."""
    values = [s.data[c] if c is not None else None for c in s.memory]
    sources = list(range(s.num_players))
    rows = [values.copy()]
    stack = s.pending
    if patch:
        stack = stack + [Pending(s.current, patch.card, patch.kind, patch.targets)]
    for op in reversed(stack):
        if op.kind == "xor":
            values[op.targets[0]] ^= s.data[op.card]
        elif op.kind == "xchg":
            a, b = op.seat, op.targets[0]
            values[a], values[b] = values[b], values[a]
            sources[a], sources[b] = sources[b], sources[a]
        elif op.kind == "mov":
            dst, src = op.targets
            values[dst], sources[dst] = values[src], sources[src]
        elif op.kind != "nop":
            raise ValueError("unknown stack instruction")
        rows.append(values.copy())
    return rows, sources


def _stack_step(s: GameState, a: Action) -> None:
    seat, n = s.current, s.num_players
    per = s.stats.per_seat
    if s.decisions:
        _, value = s.decisions.pop(0)
        if a.kind == "execute":
            per[seat]["executes"] += 1
            _execute_value(s, seat, value)
        else:
            per[seat]["discards"] += 1
        if not s.decisions:
            if s.round < s.config.rounds:
                s.discard.extend(s.memory)
                s.discard.extend(op.card for op in s.pending)
                s.memory = [None] * n
                s.pending.clear()
                for i in range(n):
                    _draw(s, i, s.config.hand_size - len(s.players[i].hand))
            _end_round(s)
        return

    s.players[seat].hand.remove(a.card)
    per[seat]["loads" if a.kind == "load" else a.kind] += 1
    s.stats.by_type[a.kind.upper()][0] += 1
    if a.kind == "load":
        s.memory[(seat + 1) % n] = a.card
    else:
        s.pending.append(Pending(seat, a.card, a.kind, a.targets))
    s.turn_in_round += 1
    if s.turn_in_round != 2 * n:
        return

    rows, sources = stack_trace(s)
    _log(s, "-- Run stack (top first) --")
    for op, row in zip(reversed(s.pending), rows[1:]):
        _log(s, f"  {stack_instruction(s, op.seat, op)} -> " + " ".join(f"{v:X}" for v in row))
    for i in s.order:
        s.decisions.append((i, rows[-1][i]))
        s.stats.echoes += 1
        per[i]["captures"] += 1
        if sources[i] != i:
            s.stats.stolen += 1
            per[i]["hijacks"] += 1
            per[sources[i]]["hijacked"] += 1
            s.stats.by_type["LOAD"][2] += 1


def _end_round(state: GameState) -> None:
    _log(state, f"-- End of round {state.round} --")
    if state.config.cpu_cycle == "round":
        resolve_manipulations(state)
        _echo_last_slot(state)
        _shift(state)
    state.turn_in_round = 0
    state.start_seat = (state.start_seat + 1) % state.num_players
    if state.round >= state.config.rounds:
        _end_game(state)
    else:
        state.round += 1
        _start_round(state)


def _start_round(state: GameState) -> None:
    cfg = state.config
    n = state.num_players
    rotation = [(state.start_seat + i) % n for i in range(n)]
    by_score = cfg.turn_order == "score" or (cfg.turn_order == "score_final" and state.round == cfg.rounds)
    if by_score:
        # Leader acts first, so the trailing player gets the last word.
        pos = {seat: k for k, seat in enumerate(rotation)}
        rotation.sort(key=lambda i: (-state.players[i].vp, pos[i]))
    state.order = rotation
    state.tokens = [cfg.turns_per_round] * n
    state.passed = [False] * n
    if cfg.secret_locks and _open_cards(state):
        state.bidding, state.bids = list(state.order), []
    _log(state, f"-- Round {state.round}: order " + " ".join(chr(65 + i) for i in state.order) + " --")


def _end_game(state: GameState) -> None:
    L = state.config.track_length
    if state.config.final_cascade and state.config.cpu_cycle == "turn":
        _log(state, "-- Final cascade --")
        while state.slots[0]:
            _echo_card(state, state.slots[0].pop(0))
    elif state.config.final_cascade:
        _log(state, "-- Final cascade --")
        for _ in range(L):
            _echo_last_slot(state)
            _shift(state)
    else:
        for tc in state.track_cards():
            for seat, n in enumerate(tc.cubes):
                state.players[seat].supply += n
            state.discard.append(tc.card)
        state.slots = [[] for _ in range(L + 1)]
    if state.decisions:
        state.ending = True     # players still decide on the cascade's captures
        return
    _finalize(state)


def _finalize(state: GameState) -> None:
    state.ending = False
    state.game_over = True
    _log(state, "Final: " + ", ".join(f"{chr(65 + i)} {p.vp} VP" for i, p in enumerate(state.players)))


def rank_key(rule: str, vp: int, programs: int, supply: int, rounds: tuple[int, ...] = ()) -> tuple[int, ...]:
    """Final ranking key: VP first, then the configured tie-breaker."""
    if rule == "none":
        return (vp,)
    if rule == "finish":
        # Earlier completion wins. Compare the last program first, then work back.
        return (vp, programs, *(-r for r in reversed(rounds)))
    if rule == "programs":
        return (vp, programs, supply)
    return (vp, supply)


def winners(state: GameState, rule: str | None = None) -> list[int]:
    """Highest rank_key; anyone still level shares the win."""
    rule = rule or state.config.tie_break
    key = [rank_key(rule, p.vp, p.programs, p.supply, p.program_rounds) for p in state.players]
    best = max(key)
    return [i for i, k in enumerate(key) if k == best]


def validate(state: GameState, kind: str, card: int | None = None,
             targets: tuple[int, ...] | list[int] = (), extra: tuple[int, ...] | list[int] = ()) -> Action | str:
    """Check a requested move for the player to act (mirrors validate in
    web/engine.js). Returns the canonical legal Action, or an error message.
    legal_actions lists one copy per card type, so a request naming another
    copy of the same type is matched by type and mapped back to its own id."""
    legal = [a for a in legal_actions(state) if not a.swap]
    if state.config.cpu_cycle == "stack":
        action = Action(kind, card, tuple(targets), tuple(extra))
        return action if action in legal else "Not a legal v2 move for this phase."
    key = lambda ts: tuple(sorted(ts))  # noqa: E731
    want = key(targets)
    extra = tuple(extra)
    if kind in ("execute", "bank"):
        for a in legal:
            if a.kind == kind:
                return a
        return "No captured data to decide on."
    if kind == "play":
        me = state.players[state.current]
        if card is None or card not in me.hand:
            return "That card is not in your hand."
        name = state.table[card].name
        for a in legal:
            if a.kind != "play" or state.table[a.card].name != name:
                continue
            fix = lambda ts: tuple(card if t == a.card else t for t in ts)  # noqa: E731
            if key(fix(a.targets)) == want and fix(a.extra) == extra:
                return Action("play", card, fix(a.targets), fix(a.extra))
        return "Not a legal play with those targets."
    for a in legal:
        if a.kind == kind and key(a.targets) == want and a.extra == extra:
            return a
    return "Not legal right now."
