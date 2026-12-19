"""Game state. Plain data with a fast clone(); all rules live in engine.py."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .cards import PROGRAM_DECK, CardType, bits, build_card_table, build_data
from .config import GameConfig


@dataclass
class PlayerState:
    hand: list[int]
    supply: int        # cubes ready to use
    reserve: int       # cubes not yet earned (gained via card effects)
    vp: int = 0
    programs: int = 0  # program sheets completed
    program_rounds: tuple[int, ...] = ()  # public completion history, oldest first

    def clone(self) -> PlayerState:
        return PlayerState(list(self.hand), self.supply, self.reserve, self.vp, self.programs, self.program_rounds)


@dataclass
class TrackCard:
    card: int                  # physical card id
    owner: int                 # seat that played it
    cubes: list[int]           # cubes per seat

    def clone(self) -> TrackCard:
        return TrackCard(self.card, self.owner, list(self.cubes))


@dataclass(frozen=True)
class Pending:
    """A queued instruction. Targets are memory addresses in v2, card IDs otherwise."""
    seat: int
    card: int
    kind: str
    targets: tuple[int, ...]


@dataclass(frozen=True)
class Sheet:
    """A secret program sheet: turn INPUT into OUTPUT for the bonus."""
    inp: int
    out: int
    bonus: int


@dataclass
class Stats:
    echoes: int = 0
    stolen: int = 0            # echo paid someone other than the owner
    fizzled: int = 0           # tied with owner absent -> nobody paid
    manip_fizzled: int = 0     # manipulation whose target had already left
    active_captures: int = 0   # echo paid the player whose turn triggered it
    sheets: int = 0            # program sheets completed
    actions: dict[str, int] = field(default_factory=lambda: {"play": 0, "draw": 0, "commit": 0, "pass": 0})
    # per card type: [times played, echo VP paid out, times stolen]
    by_type: dict[str, list[int]] = field(default_factory=dict)
    # per seat, for player statistics (not rules): see SEAT_STATS
    per_seat: list[dict[str, int]] = field(default_factory=list)

    def clone(self) -> Stats:
        return Stats(self.echoes, self.stolen, self.fizzled, self.manip_fizzled, self.active_captures,
                     self.sheets, dict(self.actions), {k: list(v) for k, v in self.by_type.items()},
                     [dict(d) for d in self.per_seat])


# captures: data cards won; hijacks: won from a card someone else loaded; hijacked: own loaded
# cards won by someone else; lost: own cards whose data was lost to a tie; executes/banks: decisions;
# banked_vp: VP from banking; loads/fetches/placements: turn actions; guard_locks / contest_locks:
# locks placed (not the automatic one on loading) on your own loaded cards / on other players' cards.
SEAT_STATS = ("captures", "hijacks", "hijacked", "lost", "executes", "banks", "banked_vp",
              "loads", "fetches", "placements", "guard_locks", "contest_locks",
              "xor", "xchg", "mov", "nop", "discards")


@dataclass
class GameState:
    config: GameConfig
    table: list[CardType]                # card id -> type (shared, never mutated)
    players: list[PlayerState]
    deck: list[int]
    discard: list[int]
    slots: list[list[TrackCard]]         # slots[0] = Incoming, slots[L] = echoes next
    pending: list[Pending]
    rng: random.Random | StackRng
    round: int = 1
    turn_in_round: int = 0               # turns taken so far this round
    start_seat: int = 0
    order: list[int] = field(default_factory=list)    # seat order this round
    tokens: list[int] = field(default_factory=list)   # actions left this round ("hold" structure)
    passed: list[bool] = field(default_factory=list)  # passed since the last action ("hold")
    # --- Race Condition payload ---
    data: list[int] = field(default_factory=list)            # card id -> 4-bit data
    registers: list[int] = field(default_factory=list)       # public, per seat
    sheets: list[Sheet | None] = field(default_factory=list) # secret, per seat
    sheet_deck: list[Sheet] = field(default_factory=list)
    spares: list[list[Sheet]] = field(default_factory=list)  # experiment: extra programs held, per seat
    decisions: list[tuple[int, int]] = field(default_factory=list)  # (seat, card ID in v1 or delivered value in v2)
    memory: list[int | None] = field(default_factory=list)  # v2: physical input card at each address
    bidding: list[int] = field(default_factory=list)         # experiment secret_locks: seats still to place
    bids: list[tuple[int, int]] = field(default_factory=list)  # (seat, card) locks placed in secret this round
    ending: bool = False                                     # game ended, decisions still to resolve
    game_over: bool = False
    log: list[str] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)
    keep_log: bool = True

    @property
    def num_players(self) -> int:
        return len(self.players)

    @property
    def current(self) -> int:
        """Who must act now: a player deciding on captured data, else the turn player."""
        if self.decisions:
            return self.decisions[0][0]
        if self.bidding:
            return self.bidding[0]
        return self.turn_seat

    @property
    def turn_seat(self) -> int:
        n = self.num_players
        t = self.turn_in_round
        i = t % n
        if self.config.turn_pattern == "snake" and self.config.turn_structure == "fixed" and (t // n) % 2:
            i = n - 1 - i
        return self.order[i]

    def clone(self, keep_log: bool = False) -> GameState:
        if isinstance(self.rng, StackRng):
            rng = StackRng(self.rng.seed32)
        else:
            rng = random.Random()
            rng.setstate(self.rng.getstate())
        return GameState(
            config=self.config,
            table=self.table,
            players=[p.clone() for p in self.players],
            deck=list(self.deck),
            discard=list(self.discard),
            slots=[[tc.clone() for tc in slot] for slot in self.slots],
            pending=list(self.pending),
            rng=rng,
            round=self.round,
            turn_in_round=self.turn_in_round,
            start_seat=self.start_seat,
            order=list(self.order),
            tokens=list(self.tokens),
            passed=list(self.passed),
            data=self.data,
            registers=list(self.registers),
            sheets=list(self.sheets),
            sheet_deck=list(self.sheet_deck),
            spares=[list(x) for x in self.spares],
            decisions=list(self.decisions),
            memory=list(self.memory),
            bidding=list(self.bidding),
            bids=list(self.bids),
            ending=self.ending,
            game_over=self.game_over,
            log=list(self.log) if keep_log else [],
            stats=self.stats.clone(),
            keep_log=keep_log,
        )

    # --- queries -----------------------------------------------------------

    def track_cards(self) -> list[TrackCard]:
        return [tc for slot in self.slots for tc in slot]

    def find(self, card: int) -> tuple[int, int] | None:
        """(slot index, position in slot) of a card on the track, or None."""
        for s, slot in enumerate(self.slots):
            for i, tc in enumerate(slot):
                if tc.card == card:
                    return s, i
        return None

    def name(self, card: int) -> str:
        return f"{self.table[card].name}#{card}"

    def determinize(self, seat: int, rng: random.Random) -> GameState:
        """A copy in which everything `seat` cannot see (deck order, other
        hands) is reshuffled. Bots only ever receive determinized copies, so
        they cannot cheat by peeking."""
        s = self.clone()
        hidden = list(s.deck)
        for i, p in enumerate(s.players):
            if i != seat:
                hidden.extend(p.hand)
        rng.shuffle(hidden)
        for i, p in enumerate(s.players):
            if i != seat:
                n = len(p.hand)
                p.hand, hidden = hidden[:n], hidden[n:]
        s.deck = hidden
        # Opponents' sheet OUTPUTs are secret: guess one that isn't already reached.
        for i, sh in enumerate(s.sheets):
            if i != seat and sh is not None:
                if self.config.cpu_cycle == "stack":
                    candidates = [b for a, b in PROGRAM_DECK if a == sh.inp and b != s.registers[i]]
                    out = rng.choice(candidates)
                    s.sheets[i] = Sheet(sh.inp, out, s.config.sheet_bonus_per_bit * bits(sh.inp ^ out))
                    continue
                out = rng.choice([v for v in range(1 << s.config.register_bits) if v != s.registers[i]])
                s.sheets[i] = Sheet(sh.inp, out, sh.bonus)
        for i, held in enumerate(s.spares):
            if i != seat:
                s.spares[i] = [Sheet(sh.inp, rng.choice([v for v in range(1 << s.config.register_bits)
                                                         if v != s.registers[i]]), sh.bonus) for sh in held]
        rng.shuffle(s.sheet_deck)
        # Experiment secret_locks: other players' locks placed this round are not yet revealed.
        for i, card in s.bids:
            if i != seat:
                loc = s.find(card)
                if loc is not None:
                    s.slots[loc[0]][loc[1]].cubes[i] -= 1
                    s.players[i].supply += 1
        s.bids = [b for b in s.bids if b[0] == seat]
        s.rng = random.Random(rng.random())
        return s


class StackRng:
    """Same Mulberry32 shuffle as web/engine.js so v2 deals replay on either engine."""

    def __init__(self, seed: int):
        self.seed32 = seed & 0xffffffff

    def shuffle(self, cards: list) -> None:
        for i in range(len(cards) - 1, 0, -1):
            self.seed32 = (self.seed32 + 0x6D2B79F5) & 0xffffffff
            t = self.seed32
            t = ((t ^ (t >> 15)) * (t | 1)) & 0xffffffff
            t ^= (t + (t ^ (t >> 7)) * (t | 61)) & 0xffffffff
            j = ((t ^ (t >> 14)) * (i + 1)) >> 32
            cards[i], cards[j] = cards[j], cards[i]


def new_game(num_players: int, config: GameConfig | None = None, seed: int | None = None,
             keep_log: bool = True, rng: random.Random | None = None) -> GameState:
    """`rng` lets tests inject a replaying RNG (see tests/test_parity.py)."""
    if not 2 <= num_players <= 5:
        raise ValueError("Contested Echoes supports 2-5 players")
    config = config or GameConfig()
    if rng is None and config.cpu_cycle == "stack":
        rng = StackRng(seed if seed is not None else random.getrandbits(32))
    rng = rng or random.Random(seed)
    table = build_card_table(config.deck)
    deck = list(range(len(table)))
    rng.shuffle(deck)
    players = []
    for _ in range(num_players):
        hand, deck = deck[:config.hand_size], deck[config.hand_size:]
        players.append(PlayerState(hand, config.start_cubes, config.cube_cap - config.start_cubes))
    state = GameState(
        config=config, table=table, players=players, deck=deck, discard=[],
        slots=[[] for _ in range(config.track_length + 1)], pending=[], rng=rng,
        keep_log=keep_log,
    )
    if config.payload:
        state.data = build_data(config.deck)
        sheets = make_sheets(config)
        rng.shuffle(sheets)
        state.sheet_deck = sheets
        for _ in range(num_players):
            sh = state.sheet_deck.pop()
            state.sheets.append(sh)
            state.registers.append(sh.inp)
        state.spares = [[state.sheet_deck.pop() for _ in range(config.programs_held - 1) if state.sheet_deck]
                        for _ in range(num_players)]
    state.order = list(range(num_players))
    state.tokens = [config.turns_per_round] * num_players
    state.passed = [False] * num_players
    for ct in config.deck:
        state.stats.by_type[ct.name] = [0, 0, 0]
    if config.cpu_cycle == "stack":
        # Pick the first scheduler tie-break seat fairly, then rotate each round.
        boot = list(state.order)
        rng.shuffle(boot)
        state.start_seat = boot[0]
        state.order = state.order[boot[0]:] + state.order[:boot[0]]
        state.memory = [None] * num_players
        state.stats.by_type = {k: [0, 0, 0] for k in ("LOAD", "XOR", "XCHG", "MOV", "NOP")}
    state.stats.per_seat = [dict.fromkeys(SEAT_STATS, 0) for _ in range(num_players)]
    state.log.append(f"New game: {num_players} players, seed {seed}")
    return state


def make_sheets(config: GameConfig) -> list[Sheet]:
    """The program deck before shuffling, in a fixed order.
    "printed": the 40 program cards of the physical game; "all": one sheet per
    (input, output) pair. Either way only pairs at an allowed distance."""
    if config.sheet_deck == "printed":
        pairs = list(PROGRAM_DECK)
    else:
        values = range(1 << config.register_bits)
        pairs = [(a, b) for a in values for b in values]
    out = [Sheet(a, b, config.sheet_bonus_per_bit * bits(a ^ b)) for a, b in pairs
           if bits(a ^ b) in config.sheet_distances]
    if not out:
        raise ValueError(f"no programs at distances {config.sheet_distances} in the {config.sheet_deck} deck")
    return out
