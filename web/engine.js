/* Contested Echoes - JavaScript port of echoes/ (Python is the reference).
 * Keep in step with echoes/engine.py; tests/test_parity.py replays games
 * recorded from this file through the Python engine and compares logs.
 * Works in the browser (window.Echoes) and in Node (module.exports). */
const Echoes = (() => {
  "use strict";

  // ---- cards (mirror echoes/cards.py) -------------------------------------
  const MANIPULATIONS = ["delay", "rush", "swap", "sabotage"];
  const TARGETS_NEEDED = { delay: 1, rush: 1, sabotage: 1, swap: 2 };
  const E = (vp = 0, cubes = 0, draw = 0) => ({ vp, cubes, draw });
  const DEFAULT_DECK = [
    { name: "Harvest", kind: "plain", now: E(1), echo: E(3), count: 8 },
    { name: "Windfall", kind: "plain", now: E(), echo: E(6), count: 4 },
    { name: "Recruit", kind: "plain", now: E(0, 1), echo: E(1, 2), count: 6 },
    { name: "Scout", kind: "plain", now: E(0, 0, 1), echo: E(1, 0, 2), count: 6 },
    { name: "Rally", kind: "rally", now: E(), echo: E(2), count: 5 },
    { name: "Delay", kind: "delay", now: E(), echo: E(2), count: 4 },
    { name: "Rush", kind: "rush", now: E(), echo: E(2), count: 4 },
    { name: "Swap", kind: "swap", now: E(), echo: E(2), count: 3 },
    { name: "Sabotage", kind: "sabotage", now: E(), echo: E(2), count: 4 },
  ];
  // Race Condition deck (mirror echoes/cards.py RACE_DECK): one 4-bit data pattern per copy.
  const RACE_DECK = [
    { name: "ADD", kind: "plain", now: E(1), echo: E(), count: 8, data: [1, 2, 4, 8, 1, 2, 4, 8] },
    { name: "FORK", kind: "plain", now: E(0, 1), echo: E(), count: 6, data: [1, 2, 4, 8, 3, 12] },
    { name: "FETCH", kind: "plain", now: E(0, 0, 1), echo: E(), count: 6, data: [8, 4, 2, 1, 5, 10] },
    { name: "LOCK", kind: "rally", now: E(), echo: E(), count: 5, data: [1, 2, 4, 8, 6] },
    { name: "NOP", kind: "delay", now: E(), echo: E(), count: 4, data: [1, 2, 4, 8] },
    { name: "JMP", kind: "rush", now: E(), echo: E(), count: 4, data: [8, 4, 2, 1] },
    { name: "XCHG", kind: "swap", now: E(), echo: E(), count: 3, data: [9, 6, 3] },
    { name: "KILL", kind: "sabotage", now: E(), echo: E(), count: 4, data: [1, 2, 4, 8] },
    { name: "DATA", kind: "plain", now: E(), echo: E(), count: 4, data: [7, 11, 13, 14] },
  ];
  const singles = Array(4).fill([1, 2, 4, 8]).flat();
  const STACK_DECK = [
    { name: "XCHG", kind: "plain", count: 22, data: [...singles, 3, 6, 9, 12, 7, 14] },
    { name: "MOV", kind: "plain", count: 22, data: [...singles, 3, 5, 6, 10, 11, 13] },
  ];
  const bits = (x) => { let n = 0; while (x) { n += x & 1; x >>= 1; } return n; };
  const hex = (x) => x.toString(16).toUpperCase();
  const KIND_TEXT = {
    plain: "",
    rally: "Place up to 2 cubes on any cards",
    delay: "Round end: target moves 1 slot away from the echo end",
    rush: "Round end: target moves 1 slot toward the echo end",
    swap: "Round end: two targets swap places",
    sabotage: "Round end: remove 2 opposing cubes from target",
  };
  function describeEffect(e) {
    const p = [];
    if (e.vp) p.push(`+${e.vp} VP`);
    if (e.cubes) p.push(`+${e.cubes} cube${e.cubes > 1 ? "s" : ""}`);
    if (e.draw) p.push(`draw ${e.draw}`);
    return p.join(", ") || "-";
  }

  // ---- config (mirror echoes/config.py) -----------------------------------
  const DEFAULT_CONFIG = {
    rounds: 6, turns_per_round: 2, track_length: 2, hand_size: 5, draw_count: 2,
    hand_limit: 7, start_cubes: 5, cube_cap: 10, commit_cubes: 2, rally_cubes: 2,
    sabotage_strength: 2, auto_stake: true, echo_to_owner: false,
    tie_rule: "owner_then_fizzle", tie_break: "supply", final_cascade: true, lock_echo_slot: false,
    turn_order: "rotate", turn_pattern: "cycle", turn_structure: "fixed",
    cpu_cycle: "round", pipeline_depth: 4, payload: false, sheet_distances: [2, 3], sheet_bonus_per_bit: 3, sheet_deck: "all", register_bits: 4, modules: [],
    bonus_lock: "off", secret_locks: 0,
  };
  // Mirror echoes/config.py MODULE_SETTINGS: the settings each optional module switches on.
  const MODULE_SETTINGS = {
    "lock-and-load": { bonus_lock: "any" },      // a load or fetch also places 1 lock
    "secret-locks": { secret_locks: 3 },         // no lock turn; up to 3 secret locks each round
  };
  // Mirror echoes/config.py race_condition()
  const RACE_CONFIG = { deck: RACE_DECK, payload: true, cpu_cycle: "turn", pipeline_depth: 6,
                        lock_echo_slot: true, turn_order: "score",
                        sheet_distances: [1, 2], sheet_bonus_per_bit: 4, sheet_deck: "printed", tie_break: "programs" };

  const STACK_CONFIG = { ...RACE_CONFIG, deck: STACK_DECK, cpu_cycle: "stack", auto_stake: false,
    start_cubes: 0, cube_cap: 0, lock_echo_slot: false, final_cascade: false, tie_break: "finish" };

  // Mirror echoes/cards.py PROGRAM_DECK: the 40 printed program cards (input, output).
  const PROGRAM_DECK = [
    [0, 8], [1, 5], [2, 10], [3, 7], [4, 6], [5, 1], [6, 4], [7, 3],
    [8, 0], [9, 11], [10, 2], [11, 9], [12, 13], [13, 12], [14, 15], [15, 14],
    [0, 12], [1, 2], [1, 7], [2, 4], [2, 11], [3, 5], [3, 15], [4, 1],
    [5, 0], [5, 3], [6, 12], [7, 13], [7, 14], [8, 2], [9, 0], [9, 3],
    [10, 6], [10, 9], [11, 8], [12, 9], [13, 1], [13, 4], [14, 13], [15, 10],
  ];
  function makeSheets(cfg) {
    const pairs = [];
    if (cfg.sheet_deck === "printed") pairs.push(...PROGRAM_DECK);
    else for (let a = 0; a < 1 << cfg.register_bits; a++) for (let b = 0; b < 1 << cfg.register_bits; b++) pairs.push([a, b]);
    const out = [];
    for (const [a, b] of pairs) {
      const d = bits(a ^ b);
      if (cfg.sheet_distances.includes(d)) out.push({ inp: a, out: b, bonus: cfg.sheet_bonus_per_bit * d });
    }
    if (!out.length) throw new Error(`no programs at distances ${cfg.sheet_distances} in the ${cfg.sheet_deck} deck`);
    return out;
  }

  // ---- RNG: seeded mulberry32 with a recorder for parity tests -------------
  function makeRng(seed) {
    let a = seed >>> 0;
    const rng = {
      random() {
        a = (a + 0x6d2b79f5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      },
      int(n) { return Math.floor(rng.random() * n); },
      choice(arr) { return arr[rng.int(arr.length)]; },
      shuffle(arr) {
        for (let i = arr.length - 1; i > 0; i--) {
          const j = rng.int(i + 1);
          [arr[i], arr[j]] = [arr[j], arr[i]];
        }
        if (rng.trace) rng.trace.push(arr.slice());
        return arr;
      },
      trace: null,
    };
    return rng;
  }

  // ---- state ---------------------------------------------------------------
  function buildTable(deck) {
    const t = [];
    for (const ct of deck) for (let i = 0; i < ct.count; i++) t.push(ct);
    return t;
  }

  function newGame(numPlayers, config = {}, seed = 1, opts = {}) {
    if (numPlayers < 2 || numPlayers > 5) throw new Error("2-5 players");
    const cfg = { ...DEFAULT_CONFIG, ...config };
    if (cfg.cpu_cycle === "stack" && (cfg.modules.length || cfg.start_cubes || cfg.cube_cap ||
        cfg.bonus_lock !== "off" || cfg.secret_locks || cfg.turn_pattern !== "cycle" ||
        cfg.turn_structure !== "fixed" || cfg.turns_per_round !== 2 || cfg.hand_size !== 5 ||
        cfg.hand_limit < 5 || !cfg.payload)) throw new Error("Use the Race Condition v2 preset");
    for (const m of cfg.modules || []) Object.assign(cfg, MODULE_SETTINGS[m] || {});
    const deckSpec = config.deck || DEFAULT_DECK;
    const rng = opts.rng || makeRng(seed);
    const table = buildTable(deckSpec);
    let deck = table.map((_, i) => i);
    rng.shuffle(deck);
    const players = [];
    for (let i = 0; i < numPlayers; i++) {
      players.push({ hand: deck.slice(0, cfg.hand_size), supply: cfg.start_cubes,
                     reserve: cfg.cube_cap - cfg.start_cubes, vp: 0, programs: 0, programRounds: [] });
      deck = deck.slice(cfg.hand_size);
    }
    const s = {
      config: cfg, deckSpec, table, players, deck, discard: [],
      slots: Array.from({ length: cfg.track_length + 1 }, () => []),
      pending: [], rng, round: 1, turnInRound: 0, startSeat: 0,
      order: players.map((_, i) => i), tokens: players.map(() => cfg.turns_per_round),
      passed: players.map(() => false), gameOver: false, keepLog: opts.keepLog !== false,
      log: [`New game: ${numPlayers} players, seed ${seed}`],
      stats: { echoes: 0, stolen: 0, fizzled: 0, active: 0, sheets: 0, actions: { play: 0, draw: 0, commit: 0, pass: 0 } },
      lastEvents: [],
      data: [], registers: [], sheets: [], sheetDeck: [], decisions: [], ending: false,
      bidding: [], bids: [], memory: cfg.cpu_cycle === "stack" ? players.map(() => null) : [],
    };
    if (cfg.payload) {
      for (const ct of deckSpec) for (let i = 0; i < ct.count; i++) s.data.push(ct.data ? ct.data[i] : 0);
      s.sheetDeck = makeSheets(cfg);
      rng.shuffle(s.sheetDeck);
      for (let i = 0; i < numPlayers; i++) { const sh = s.sheetDeck.pop(); s.sheets.push(sh); s.registers.push(sh.inp); }
    }
    if (cfg.cpu_cycle === "stack") {
      s.startSeat = rng.shuffle(s.order.slice())[0];
      s.order = s.order.slice(s.startSeat).concat(s.order.slice(0, s.startSeat));
    }
    return s;
  }

  const L = (s) => s.config.track_length;
  const seatChar = (i) => String.fromCharCode(65 + i);
  const cardName = (s, c) => `${s.table[c].name}#${c}`;
  const mod = (a, n) => ((a % n) + n) % n;

  function current(s) {
    if (s.decisions.length) return s.decisions[0][0];
    if (s.bidding && s.bidding.length) return s.bidding[0];
    return turnSeat(s);
  }
  function turnSeat(s) {
    const n = s.players.length;
    const t = s.turnInRound;
    let i = t % n;
    if (s.config.turn_pattern === "snake" && s.config.turn_structure === "fixed" && Math.floor(t / n) % 2) i = n - 1 - i;
    return s.order[i];
  }

  function clone(s) {
    const rngState = s.rng;
    return {
      ...s,
      players: s.players.map((p) => ({ ...p, hand: p.hand.slice() })),
      deck: s.deck.slice(), discard: s.discard.slice(),
      slots: s.slots.map((sl) => sl.map((tc) => ({ ...tc, cubes: tc.cubes.slice() }))),
      pending: s.pending.slice(), order: s.order.slice(), tokens: s.tokens.slice(),
      passed: s.passed.slice(), log: [], keepLog: false, lastEvents: [],
      stats: { ...s.stats, actions: { ...s.stats.actions } },
      registers: s.registers.slice(), sheets: s.sheets.slice(), sheetDeck: s.sheetDeck.slice(),
      decisions: s.decisions.map((d) => d.slice()),
      memory: s.memory.slice(),
      bidding: (s.bidding || []).slice(), bids: (s.bids || []).map((b) => b.slice()),
      rng: rngState,
    };
  }

  function trackCards(s) { return s.slots.flat(); }
  function find(s, card) {
    for (let si = 0; si < s.slots.length; si++) {
      const i = s.slots[si].findIndex((tc) => tc.card === card);
      if (i >= 0) return [si, i];
    }
    return null;
  }

  /** Re-deal everything `seat` cannot see (deck order, other hands). */
  function determinize(s, seat, rng) {
    const d = clone(s);
    let hidden = d.deck.slice();
    d.players.forEach((p, i) => { if (i !== seat) hidden.push(...p.hand); });
    rng.shuffle(hidden);
    d.players.forEach((p, i) => {
      if (i !== seat) { const n = p.hand.length; p.hand = hidden.slice(0, n); hidden = hidden.slice(n); }
    });
    d.deck = hidden;
    d.sheets = d.sheets.map((sh, i) => {
      if (i === seat || !sh) return sh;
      if (s.config.cpu_cycle === "stack") {
        const [, out] = rng.choice(PROGRAM_DECK.filter(([a,b]) => a === sh.inp && b !== d.registers[i]));
        return { inp: sh.inp, out, bonus: s.config.sheet_bonus_per_bit * bits(sh.inp ^ out) };
      }
      const opts = []; for (let v = 0; v < 1 << d.config.register_bits; v++) if (v !== d.registers[i]) opts.push(v);
      return { inp: sh.inp, out: rng.choice(opts), bonus: sh.bonus };
    });
    rng.shuffle(d.sheetDeck);
    hideBids(d, seat);
    d.rng = makeRng(rng.int(2 ** 31));
    return d;
  }
  /** Secret locks: take other players' locks placed this round off the board (back to supply). */
  function hideBids(d, seat) {
    for (const [i, card] of d.bids || []) {
      if (i === seat) continue;
      const loc = find(d, card);
      if (loc) { d.slots[loc[0]][loc[1]].cubes[i] -= 1; d.players[i].supply += 1; }
    }
    d.bids = (d.bids || []).filter((b) => b[0] === seat);
  }
  /** What `seat` may see of the board, for drawing it (keeps the log; hides secret locks). */
  function viewFor(s, seat) {
    if (!s.bids || !s.bids.some((b) => b[0] !== seat)) return s;
    const v = { ...s, players: s.players.map((p) => ({ ...p })),
                slots: s.slots.map((sl) => sl.map((tc) => ({ ...tc, cubes: tc.cubes.slice() }))) };
    hideBids(v, seat);
    return v;
  }

  // ---- queries -------------------------------------------------------------
  function claimant(tc, s) {
    const cfg = s.config;
    if (cfg.echo_to_owner) return tc.owner;
    const best = Math.max(...tc.cubes);
    if (best === 0) return tc.owner;
    const leaders = tc.cubes.map((c, i) => [c, i]).filter(([c]) => c === best).map(([, i]) => i);
    if (leaders.length === 1) return leaders[0];
    if (leaders.includes(tc.owner)) return tc.owner;
    if (cfg.tie_rule === "owner_then_seat") {
      const n = s.players.length;
      return leaders.reduce((a, b) => (mod(a - tc.owner, n) <= mod(b - tc.owner, n) ? a : b));
    }
    return null;
  }

  function combosWithReplacement(arr, k) {
    const out = [];
    const rec = (start, acc) => {
      if (acc.length === k) { out.push(acc.slice()); return; }
      for (let i = start; i < arr.length; i++) { acc.push(arr[i]); rec(i, acc); acc.pop(); }
    };
    rec(0, []);
    return out;
  }
  function combinations(arr, k) {
    const out = [];
    const rec = (start, acc) => {
      if (acc.length === k) { out.push(acc.slice()); return; }
      for (let i = start; i < arr.length; i++) { acc.push(arr[i]); rec(i + 1, acc); acc.pop(); }
    };
    rec(0, []);
    return out;
  }
  function placements(cards, k) {
    const out = [];
    for (let n = 1; n <= k; n++) out.push(...combosWithReplacement(cards, n));
    return out;
  }

  function isLockedPosition(cfg, si, i) {
    if (cfg.cpu_cycle === "turn") return si === 0 && i === 0;   // front of the program stack
    return si === cfg.track_length;
  }
  function openCards(s) {
    const out = [];
    s.slots.forEach((slot, si) => slot.forEach((tc, i) => {
      if (!(s.config.lock_echo_slot && isLockedPosition(s.config, si, i))) out.push(tc.card);
    }));
    return out;
  }

  function legalActions(s) {
    if (s.gameOver) return [];
    if (s.config.cpu_cycle === "stack") return stackActions(s);
    if (s.decisions.length) {
      const card = s.decisions[0][1];
      return [{ kind: "execute", card, targets: [] }, { kind: "bank", card, targets: [] }];
    }
    const cfg = s.config;
    const seat = current(s);
    const me = s.players[seat];
    const onTrack = trackCards(s).map((tc) => tc.card);
    const open = openCards(s);
    if (s.bidding && s.bidding.length) {          // secret locks: round-start placement
      return [{ kind: "bid", card: null, targets: [] },
              ...placements(open, Math.min(cfg.secret_locks, me.supply)).map((p) => ({ kind: "bid", card: null, targets: p }))];
    }
    const actions = [];
    const seen = new Set();
    for (const card of me.hand) {
      const ct = s.table[card];
      if (seen.has(ct.name)) continue;
      seen.add(ct.name);
      const stake = cfg.auto_stake && me.supply > 0 ? 1 : 0;
      for (const t of CARD_RULES[ct.kind].targets(s, seat, card, open, onTrack, stake)) actions.push({ kind: "play", card, targets: t });
    }
    if (me.hand.length < cfg.hand_limit && (s.deck.length || s.discard.length)) actions.push({ kind: "draw", card: null, targets: [] });
    if (me.supply > 0 && open.length && !cfg.secret_locks) {
      for (const p of placements(open, Math.min(cfg.commit_cubes, me.supply))) actions.push({ kind: "commit", card: null, targets: p });
    }
    const out = cfg.bonus_lock !== "off" ? withBonusLocks(s, seat, actions, open) : actions;
    if (!out.length || cfg.turn_structure === "hold") out.push({ kind: "pass", card: null, targets: [] });
    return out;
  }
  /** Lock and load: each load or fetch may also place 1 lock (mirrors _experiment_actions). */
  function withBonusLocks(s, seat, actions, open) {
    const cfg = s.config, me = s.players[seat], out = [];
    for (const a of actions) {
      out.push(a);
      if ((cfg.bonus_lock === "any" && a.kind === "play") || a.kind === "draw") {
        let used = a.kind === "play" && cfg.auto_stake && me.supply > 0 ? 1 : 0;
        if (a.kind === "play" && s.table[a.card].kind === "rally") used += a.targets.length;
        if (me.supply - used >= 1) {
          const pool = a.kind === "play" ? [...open, a.card] : open;
          for (const c of pool) out.push({ ...a, extra: [c] });
        }
      }
    }
    return out;
  }

  /** Check a requested action; returns the canonical action or an error string. */
  function validate(s, want) {
    const legal = legalActions(s);
    if (s.config.cpu_cycle === "stack") {
      const targets = want.targets || [];
      return !(want.extra || []).length && legal.find(a => a.kind === want.kind && a.card === (want.card ?? null) &&
        a.targets.length === targets.length && a.targets.every((t, i) => t === targets[i])) ||
        "Not a legal v2 move for this phase.";
    }
    const key = (ts) => ts.slice().sort((a, b) => a - b).join(",");
    if (want.kind === "execute" || want.kind === "bank") {
      return legal.find((a) => a.kind === want.kind) || "No captured data to decide on.";
    }
    const ex = (a) => (a.extra || []).join(",");
    if (want.kind === "play") {
      const name = s.table[want.card] && s.table[want.card].name;
      if (!s.players[current(s)].hand.includes(want.card)) return "That card is not in your hand.";
      for (const a of legal) {
        if (a.kind !== "play" || s.table[a.card].name !== name) continue;
        const fix = (ts) => (ts || []).map((t) => (t === a.card ? want.card : t));
        if (key(fix(a.targets)) === key(want.targets) && fix(a.extra).join(",") === ex(want)) {
          const out = { kind: "play", card: want.card, targets: fix(a.targets) };
          if (a.extra) out.extra = fix(a.extra);
          return out;
        }
      }
      return "Not a legal play with those targets.";
    }
    const ok = legal.find((a) => a.kind === want.kind && key(a.targets) === key(want.targets || []) && ex(a) === ex(want));
    return ok || "Not legal right now.";
  }

  // ---- mutation ------------------------------------------------------------
  function log(s, msg) { if (s.keepLog) { s.log.push(msg); s.lastEvents.push(msg); } }

  function describeAction(s, a) {
    if (s.config.cpu_cycle === "stack") return stackInstruction(s, current(s), a);
    const more = (a.extra || []).map((c) => ` + lock on ${cardName(s, c)}`).join("");
    if (a.kind === "play") {
      const t = a.targets.map((c) => cardName(s, c)).join(", ");
      return `play ${cardName(s, a.card)}` + (t ? ` -> ${t}` : "") + more;
    }
    if (a.kind === "draw") return "draw" + more;
    if (a.kind === "bid") return "places locks in secret";     // hidden until the reveal
    if (a.kind === "commit") return "commit cubes on " + a.targets.map((c) => cardName(s, c)).join(", ");
    if (a.kind === "execute" || a.kind === "bank") return `${a.kind} ${cardName(s, a.card)}`;
    return a.kind;
  }

  function draw(s, seat, n) {
    const p = s.players[seat];
    for (let i = 0; i < n; i++) {
      if (p.hand.length >= s.config.hand_limit) break;
      if (!s.deck.length) {
        if (!s.discard.length) break;
        s.deck = s.discard; s.discard = [];
        s.rng.shuffle(s.deck);
        log(s, "  (discard reshuffled into deck)");
      }
      p.hand.push(s.deck.pop());
    }
  }

  function applyEffect(s, seat, e) {
    const p = s.players[seat];
    p.vp += e.vp;
    const g = Math.min(e.cubes, p.reserve);
    p.reserve -= g; p.supply += g;
    if (e.draw) draw(s, seat, e.draw);
  }

  function place(s, seat, card) {
    const loc = find(s, card);
    if (!loc) throw new Error(`card ${card} not on track`);
    const p = s.players[seat];
    if (p.supply <= 0) throw new Error("no cubes");
    p.supply -= 1;
    s.slots[loc[0]][loc[1]].cubes[seat] += 1;
  }

  function step(s, a) {
    if (s.gameOver) throw new Error("game over");
    const cfg = s.config;
    const seat = current(s);
    const me = s.players[seat];
    s.lastEvents = [];
    s.stats.actions[a.kind] = (s.stats.actions[a.kind] || 0) + 1;
    log(s, `R${s.round} ${seatChar(seat)}: ${describeAction(s, a)}`);
    if (cfg.cpu_cycle === "stack") { stackStep(s, a); return; }
    if (a.kind === "execute" || a.kind === "bank") { decide(s, a); return; }
    if (s.decisions.length) throw new Error("a captured card must be executed or banked first");
    if (a.kind === "bid") { bid(s, seat, a); return; }
    if (a.kind === "play") {
      const idx = me.hand.indexOf(a.card);
      if (idx < 0) throw new Error("card not in hand");
      const ct = s.table[a.card];
      me.hand.splice(idx, 1);
      const tc = { card: a.card, owner: seat, cubes: s.players.map(() => 0) };
      if (cfg.auto_stake && me.supply > 0) { me.supply -= 1; tc.cubes[seat] = 1; }
      s.slots[0].push(tc);
      applyEffect(s, seat, ct.now);
      const onPlay = CARD_RULES[ct.kind].onPlay;
      if (onPlay) onPlay(s, seat, a.card, a.targets);
    } else if (a.kind === "draw") {
      draw(s, seat, cfg.draw_count);
    } else if (a.kind === "commit") {
      for (const t of a.targets) place(s, seat, t);
    } else if (a.kind !== "pass") throw new Error(`unknown action ${a.kind}`);
    for (const t of a.extra || []) place(s, seat, t);

    if (cfg.cpu_cycle === "turn") cpuTick(s, seat);
    if (cfg.turn_structure === "hold") { advanceHold(s, seat, a.kind !== "pass"); return; }
    s.turnInRound += 1;
    if (s.turnInRound >= cfg.turns_per_round * s.players.length) endRound(s);
  }

  /** Secret locks: one player's secret placement; all are revealed after the last (mirrors _bid). */
  function bid(s, seat, a) {
    if (!s.bidding.length || s.bidding[0] !== seat || a.targets.length > s.config.secret_locks) throw new Error("not your placement");
    for (const t of a.targets) { place(s, seat, t); s.bids.push([seat, t]); }
    s.bidding.shift();
    if (!s.bidding.length) {
      const parts = s.order.map((i) => {
        const mine = s.bids.filter((b) => b[0] === i).map((b) => cardName(s, b[1]));
        return `${seatChar(i)} ` + (mine.length ? mine.join(", ") : "none");
      });
      log(s, "  secret locks revealed: " + parts.join("; "));
      s.bids = [];
    }
  }

  function advanceHold(s, seat, acted) {
    const n = s.players.length;
    if (acted) { s.tokens[seat] -= 1; s.passed = s.players.map(() => false); }
    else s.passed[seat] = true;
    if (s.players.every((_, i) => s.passed[i] || s.tokens[i] === 0)) { endRound(s); return; }
    s.turnInRound += 1;
    while (s.tokens[turnSeat(s)] === 0 || s.passed[turnSeat(s)]) s.turnInRound += 1;
  }

  function cpuTick(s, seat) {
    resolveManipulations(s);
    const q = s.slots[0];
    if (q.length >= s.config.pipeline_depth) echoCard(s, q.shift(), seat);
  }

  function resolveManipulations(s) {
    for (const pm of s.pending) {
      const locs = pm.targets.map((t) => find(s, t));
      if (locs.some((l) => !l)) { log(s, `  ${cardName(s, pm.card)} fizzles (target gone)`); continue; }
      const resolve = CARD_RULES[pm.kind].resolve;
      if (!resolve) throw new Error(`${pm.kind} cards do not wait`);
      resolve(s, pm, locs);
    }
    s.pending = [];
  }

  // ---- card kinds (mirror CARD_RULES in echoes/engine.py) -------------------------
  // targets(s, seat, card, open, onTrack, stake): one target list per legal way to play it
  //   ([[]] = no targets, [] = cannot be played); onPlay(s, seat, card, targets) after the
  //   NOW effect; resolve(s, pending, locations) at the end of the turn, for cards that wait.
  const noTargets = () => [[]];
  function rallyTargets(s, seat, card, open, onTrack, stake) {
    const avail = Math.min(s.config.rally_cubes, s.players[seat].supply - stake);
    return [[]].concat(avail > 0 ? placements(open.concat([card]), avail) : []);
  }
  function rallyPlay(s, seat, card, targets) { for (const t of targets) place(s, seat, t); }
  const pick = (need, openOnly = false) => (s, seat, card, open, onTrack) => {
    const pool = openOnly ? open : onTrack;
    return pool.length < need ? [] : combinations(pool, need);
  };
  function wait(s, seat, card, targets) {
    s.pending.push({ seat, card, kind: s.table[card].kind, targets: targets.slice() });
  }
  function moveCard(s, pm, locs) {             // delay / rush
    const later = pm.kind === "delay";
    if (s.config.cpu_cycle === "turn") {
      const q = s.slots[0];
      const i = locs[0][1];
      const j = later ? Math.min(q.length - 1, i + 1) : Math.max(0, i - 1);
      const tc = q.splice(i, 1)[0];
      q.splice(j, 0, tc);
      log(s, `  ${cardName(s, pm.card)}: ${cardName(s, pm.targets[0])} position ${i} -> ${j}`);
      return;
    }
    const [si, i] = locs[0];
    const ns = later ? Math.max(0, si - 1) : Math.min(L(s), si + 1);
    if (ns !== si) { const tc = s.slots[si].splice(i, 1)[0]; s.slots[ns].push(tc); }
    log(s, `  ${cardName(s, pm.card)}: ${cardName(s, pm.targets[0])} slot ${si} -> ${ns}`);
  }
  function swapCards(s, pm, locs) {
    const [[s1, i1], [s2, i2]] = locs;
    const a = s.slots[s1][i1], b = s.slots[s2][i2];
    s.slots[s1][i1] = b; s.slots[s2][i2] = a;
    log(s, `  ${cardName(s, pm.card)}: swapped ${cardName(s, a.card)} and ${cardName(s, b.card)}`);
  }
  function sabotage(s, pm, locs) {
    const [si, i] = locs[0];
    const tc = s.slots[si][i];
    const n = s.players.length;
    let removed = 0;
    for (let k = 0; k < s.config.sabotage_strength; k++) {
      const victims = s.players.map((_, j) => j).filter((j) => j !== pm.seat && tc.cubes[j] > 0);
      if (!victims.length) break;
      let v = victims[0];
      for (const j of victims) {
        const kj = [tc.cubes[j], -mod(j - pm.seat, n)], kv = [tc.cubes[v], -mod(v - pm.seat, n)];
        if (kj[0] > kv[0] || (kj[0] === kv[0] && kj[1] > kv[1])) v = j;
      }
      tc.cubes[v] -= 1; s.players[v].supply += 1; removed += 1;
    }
    log(s, `  ${cardName(s, pm.card)}: removed ${removed} cube(s) from ${cardName(s, tc.card)}`);
  }
  const CARD_RULES = {
    plain: { targets: noTargets },
    rally: { targets: rallyTargets, onPlay: rallyPlay },
    delay: { targets: pick(1), onPlay: wait, resolve: moveCard },
    rush: { targets: pick(1), onPlay: wait, resolve: moveCard },
    swap: { targets: pick(2), onPlay: wait, resolve: swapCards },
    sabotage: { targets: pick(1, true), onPlay: wait, resolve: sabotage },
  };

  function echoLastSlot(s) {
    const Ln = L(s);
    for (const tc of s.slots[Ln]) echoCard(s, tc, turnSeat(s));
    s.slots[Ln] = [];
  }

  function echoCard(s, tc, active = null) {
    {
      const ct = s.table[tc.card];
      const who = claimant(tc, s);
      s.stats.echoes += 1;
      if (who !== null && who === active) s.stats.active += 1;
      if (who === null) { s.stats.fizzled += 1; log(s, `  ECHO ${cardName(s, tc.card)}: tied, fizzles`); }
      else {
        if (who !== tc.owner) s.stats.stolen += 1;
        log(s, `  ECHO ${cardName(s, tc.card)} -> ${seatChar(who)}` +
          (who !== tc.owner ? ` (stolen from ${seatChar(tc.owner)})` : "") + `: ${describeEffect(ct.echo)}`);
      }
      tc.cubes.forEach((n, seat) => { s.players[seat].supply += n; });
      s.discard.push(tc.card);
      if (who !== null) {
        applyEffect(s, who, ct.echo);
        if (s.config.payload) s.decisions.push([who, tc.card]);
      }
    }
  }

  function decide(s, a) {
    const [seat, card] = s.decisions[0];
    if (a.card !== card) throw new Error("decide on the oldest captured card first");
    s.decisions.shift();
    const who = seatChar(seat);
    const d = s.data[card];
    if (a.kind === "bank") {
      s.players[seat].vp += bits(d);
      log(s, `  ${who} banks ${hex(d)}: +${bits(d)} VP`);
    } else {
      executeValue(s, seat, d);
    }
    if (s.ending && !s.decisions.length) finalize(s);
  }

  function executeValue(s, seat, d) {
    const who = seatChar(seat);
    const before = s.registers[seat];
    s.registers[seat] ^= d;
    log(s, `  ${who} executes ${hex(d)}: register ${hex(before)} -> ${hex(s.registers[seat])}`);
    const sh = s.sheets[seat];
    if (sh && s.registers[seat] === sh.out) {
      s.players[seat].vp += sh.bonus;
      s.players[seat].programs += 1;
      s.players[seat].programRounds = s.players[seat].programRounds.concat(s.round);
      s.stats.sheets += 1;
      log(s, `  ${who} completes program ${hex(sh.inp)} -> ${hex(sh.out)}: +${sh.bonus} VP`);
      const nw = s.sheetDeck.length ? s.sheetDeck.pop() : null;
      s.sheets[seat] = nw;
      if (nw) { s.registers[seat] = nw.inp; log(s, `  ${who} loads a new program: register -> ${hex(nw.inp)}`); }
    }
  }

  // Race Condition v2. Instructions address memory slots, never physical cards.
  function stackActions(s) {
    if (s.decisions.length) return ["execute", "discard"].map(kind => ({ kind, card: null, targets: [] }));
    const seat = current(s), hand = s.players[seat].hand, n = s.players.length;
    if (s.turnInRound < n) return hand.map(card => ({ kind: "load", card, targets: [] }));
    const actions = [];
    for (const card of hand) {
      for (let i = 0; i < n; i++) actions.push({ kind: "xor", card, targets: [i] });
      if (s.table[card].name === "XCHG") {
        for (let i = 0; i < n; i++) if (i !== seat) actions.push({ kind: "xchg", card, targets: [i] });
      } else {
        for (let dst = 0; dst < n; dst++) for (let src = 0; src < n; src++)
          if (dst !== src) actions.push({ kind: "mov", card, targets: [dst, src] });
      }
      actions.push({ kind: "nop", card, targets: [] });
    }
    return actions;
  }

  function stackInstruction(s, seat, op) {
    const addr = i => `[${seatChar(i)}]`;
    const [a, b] = op.targets;
    switch (op.kind) {
      case "load": return `LOAD ${addr((seat + 1) % s.players.length)}, 0x${hex(s.data[op.card])}`;
      case "xor": return `XOR ${addr(a)}, 0x${hex(s.data[op.card])}`;
      case "xchg": return `XCHG ${addr(seat)}, ${addr(a)}`;
      case "mov": return `MOV ${addr(a)}, ${addr(b)}`;
      case "nop": return "NOP";
      default: return `${op.kind.toUpperCase()} 0x${hex(s.decisions[0][1])}`;
    }
  }

  function stackTrace(s, patch = null) {
    const values = s.memory.map(c => c === null ? null : s.data[c]);
    const sources = values.map((_, i) => i), rows = [values.slice()];
    const stack = s.pending.slice();
    if (patch) stack.push({ ...patch, seat: current(s) });
    for (const op of stack.reverse()) {
      const [a, b] = op.targets, i = op.seat;
      if (op.kind === "xor") values[a] ^= s.data[op.card];
      else if (op.kind === "xchg") {
        [values[i], values[a]] = [values[a], values[i]];
        [sources[i], sources[a]] = [sources[a], sources[i]];
      } else if (op.kind === "mov") {
        values[a] = values[b]; sources[a] = sources[b];
      } else if (op.kind !== "nop") throw new Error("unknown stack instruction");
      rows.push(values.slice());
    }
    return { rows, sources, stack };
  }

  function stackStep(s, a) {
    const seat = current(s), n = s.players.length;
    if (s.decisions.length) {
      const [, value] = s.decisions.shift();
      if (a.kind === "execute") executeValue(s, seat, value);
      if (!s.decisions.length) {
        if (s.round < s.config.rounds) {
          s.discard.push(...s.memory, ...s.pending.map(op => op.card));
          s.memory.fill(null);
          s.pending = [];
          s.players.forEach((p, i) => draw(s, i, s.config.hand_size - p.hand.length));
        }
        endRound(s);
      }
      return;
    }
    const hand = s.players[seat].hand;
    hand.splice(hand.indexOf(a.card), 1);
    if (a.kind === "load") s.memory[(seat + 1) % n] = a.card;
    else s.pending.push({ seat, card: a.card, kind: a.kind, targets: a.targets.slice() });
    s.turnInRound++;
    if (s.turnInRound !== 2 * n) return;
    const { rows, sources, stack } = stackTrace(s);
    log(s, "-- Run stack (top first) --");
    stack.forEach((op, k) => log(s, `  ${stackInstruction(s, op.seat, op)} -> ${rows[k+1].map(hex).join(" ")}`));
    for (const i of s.order) {
      s.decisions.push([i, rows[rows.length-1][i]]);
      s.stats.echoes++;
      if (sources[i] !== i) s.stats.stolen++;
    }
  }

  function shift(s) {
    for (let i = L(s); i > 0; i--) s.slots[i] = s.slots[i - 1];
    s.slots[0] = [];
  }

  function endRound(s) {
    log(s, `-- End of round ${s.round} --`);
    if (s.config.cpu_cycle === "round") { resolveManipulations(s); echoLastSlot(s); shift(s); }
    s.turnInRound = 0;
    s.startSeat = (s.startSeat + 1) % s.players.length;
    if (s.round >= s.config.rounds) endGame(s);
    else { s.round += 1; startRound(s); }
  }

  function startRound(s) {
    const cfg = s.config, n = s.players.length;
    let rot = Array.from({ length: n }, (_, i) => (s.startSeat + i) % n);
    const byScore = cfg.turn_order === "score" || (cfg.turn_order === "score_final" && s.round === cfg.rounds);
    if (byScore) {
      const pos = new Map(rot.map((seat, k) => [seat, k]));
      rot = rot.slice().sort((a, b) => (s.players[b].vp - s.players[a].vp) || (pos.get(a) - pos.get(b)));
    }
    s.order = rot;
    s.tokens = s.players.map(() => cfg.turns_per_round);
    s.passed = s.players.map(() => false);
    if (cfg.secret_locks && openCards(s).length) { s.bidding = s.order.slice(); s.bids = []; }
    log(s, `-- Round ${s.round}: order ` + s.order.map(seatChar).join(" ") + " --");
  }

  function endGame(s) {
    if (s.config.final_cascade && s.config.cpu_cycle === "turn") {
      log(s, "-- Final cascade --");
      while (s.slots[0].length) echoCard(s, s.slots[0].shift());
    } else if (s.config.final_cascade) {
      log(s, "-- Final cascade --");
      for (let i = 0; i < L(s); i++) { echoLastSlot(s); shift(s); }
    } else {
      for (const tc of trackCards(s)) {
        tc.cubes.forEach((n, seat) => { s.players[seat].supply += n; });
        s.discard.push(tc.card);
      }
      s.slots = Array.from({ length: L(s) + 1 }, () => []);
    }
    if (s.decisions.length) { s.ending = true; return; }
    finalize(s);
  }

  function finalize(s) {
    s.ending = false;
    s.gameOver = true;
    log(s, "Final: " + s.players.map((p, i) => `${seatChar(i)} ${p.vp} VP`).join(", "));
  }

  /** Final ranking key: VP first, then the configured tie-breaker (mirrors rank_key). */
  function rankKey(s, p) {
    const rule = s.config.tie_break;
    if (rule === "none") return [p.vp];
    if (rule === "finish") return [p.vp, p.programs, ...p.programRounds.slice().reverse().map(r => -r)];
    if (rule === "programs") return [p.vp, p.programs, p.supply];
    return [p.vp, p.supply];
  }
  function compareRank(a, b) {
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
    return 0;
  }
  function winners(s) {
    const keys = s.players.map((p) => rankKey(s, p));
    const best = keys.reduce((m, k) => (compareRank(k, m) > 0 ? k : m));
    return keys.map((k, i) => (compareRank(k, best) === 0 ? i : -1)).filter((i) => i >= 0);
  }

  // ---- bots (mirror echoes/bots.py) ----------------------------------------
  function randomAction(s, rng) {
    const acts = legalActions(s);
    const kinds = [...new Set(acts.map((a) => a.kind))].sort();
    const k = rng.choice(kinds);
    return rng.choice(acts.filter((a) => a.kind === k));
  }

  const W = { cube: 0.6, card: 0.8, echo: 0.8, echo_cube: 0.6, echo_card: 0.7, sheet: 0.6 };
  function sheetProgress(s, i, timeLeft) {
    const sh = s.sheets[i];
    if (!sh) return 0;
    const start = Math.max(1, bits(sh.inp ^ sh.out));
    const dist = bits(s.registers[i] ^ sh.out);
    return W.sheet * sh.bonus * Math.max(0, (start - dist) / start) * Math.min(1, 2 * timeLeft);
  }
  function dataValue(s, i, d) {
    const pips = bits(d);
    const sh = s.sheets[i];
    if (!sh) return pips;
    const d0 = bits(s.registers[i] ^ sh.out), d1 = bits(s.registers[i] ^ d ^ sh.out);
    if (d1 === 0) return Math.max(pips, sh.bonus);
    if (d1 < d0) return Math.max(pips, W.sheet * sh.bonus * (d0 - d1) / Math.max(1, bits(sh.inp ^ sh.out)));
    return pips;
  }
  function stackValue(s, seat) {
    const projected = s.decisions.length ? s.players.map(() => null) : stackTrace(s).rows.at(-1);
    for (const [i, d] of s.decisions) projected[i] = d;
    const values = s.players.map((p, i) => {
      const sh = s.sheets[i];
      if (!sh) return p.vp;
      const need = s.registers[i] ^ sh.out, distance = bits(need);
      const partial = s.round < s.config.rounds ? 2 : 0;
      const gain = d => d == null ? 0 : d === need ? sh.bonus : Math.max(0, distance - bits(need ^ d)) * partial;
      const progress = partial * (bits(sh.inp ^ sh.out) - distance);
      let score = p.vp + (projected[i] === need ? sh.bonus : progress + gain(projected[i]));
      if (!s.pending.length && !s.decisions.length) score += 0.65 * gain(projected[(i + 1) % s.players.length]);
      return score;
    });
    return values[seat] - Math.max(...values.filter((_, i) => i !== seat));
  }
  function evaluate(s, seat, previewManips = true) {
    if (s.gameOver) {
      const vps = s.players.map((p) => p.vp);
      return 100 * (vps[seat] - Math.max(...vps.filter((_, i) => i !== seat)));
    }
    if (s.config.cpu_cycle === "stack") return stackValue(s, seat);
    let pv = s;
    if (previewManips && s.pending.length) { pv = clone(s); resolveManipulations(pv); }
    const cfg = s.config;
    const timeLeft = (cfg.rounds - s.round + 1) / cfg.rounds;
    const value = s.players.map((p) => p.vp + timeLeft * (W.cube * p.supply + W.card * p.hand.length));
    for (const tc of trackCards(pv)) {
      tc.cubes.forEach((n, i) => { value[i] += timeLeft * W.cube * n; });
      const who = claimant(tc, pv);
      if (who !== null) {
        const e = s.table[tc.card].echo;
        let v = e.vp + W.echo_cube * e.cubes + W.echo_card * e.draw;
        if (cfg.payload) v += dataValue(s, who, s.data[tc.card]);
        value[who] += W.echo * v;
      }
    }
    if (cfg.payload) {
      s.players.forEach((_, i) => { value[i] += sheetProgress(s, i, timeLeft); });
      for (const [who, card] of s.decisions) value[who] += dataValue(s, who, s.data[card]);
    }
    return value[seat] - Math.max(...value.filter((_, i) => i !== seat));
  }

  function greedyChoose(s, seat, rng, noise = 0.05) {
    let best = null, bestV = -Infinity;
    for (const a of legalActions(s)) {
      const t = clone(s); t.rng = makeRng(1);
      step(t, a);
      const v = evaluate(t, seat) + rng.random() * noise;
      if (v > bestV) { best = a; bestV = v; }
    }
    return best;
  }

  function mcChoose(s, seat, rng, o = {}) {
    const opt = { candidates: 6, samples: 16, horizon: 1, rolloutK: 3, epsilon: 0.15, winBonus: 3, ...o };
    const acts = legalActions(s);
    if (acts.length === 1) return acts[0];
    const scored = acts.map((a) => { const t = clone(s); t.rng = makeRng(1); step(t, a); return [evaluate(t, seat), rng.random(), a]; });
    scored.sort((x, y) => (y[0] - x[0]) || (y[1] - x[1]));
    const cands = scored.slice(0, opt.candidates).map((x) => x[2]);
    const dr = acts.find((a) => a.kind === "draw");
    if (dr && !cands.includes(dr)) cands.push(dr);
    const stop = opt.horizon === null ? null : s.round + opt.horizon;
    const totals = cands.map(() => 0);
    for (let k = 0; k < opt.samples; k++) {
      const world = rng.int(2 ** 31);
      cands.forEach((a, i) => {
        const r = makeRng(world);
        const t = determinize(s, seat, r);
        step(t, a);
        while (!t.gameOver && (stop === null || t.round <= stop)) {
          if (r.random() < opt.epsilon) { step(t, randomAction(t, r)); continue; }
          const all = legalActions(t);
          const pool = all.length > opt.rolloutK ? Array.from({ length: opt.rolloutK }, () => randomAction(t, r)) : all;
          const me = current(t);
          let b = pool[0], bv = -Infinity;
          for (const a2 of pool) { const u = clone(t); step(u, a2); const v = evaluate(u, me, false); if (v > bv) { b = a2; bv = v; } }
          step(t, b);
        }
        let v;
        if (t.gameOver) {
          const vps = t.players.map((p) => p.vp);
          const m = vps[seat] - Math.max(...vps.filter((_, j) => j !== seat));
          v = m + (m > 0 ? opt.winBonus : 0);
        } else v = evaluate(t, seat);
        totals[i] += v;
      });
    }
    let bi = 0;
    totals.forEach((v, i) => { if (v > totals[bi]) bi = i; });
    return cands[bi];
  }

  const BOTS = {
    random: (s, seat, rng) => randomAction(s, rng),
    greedy: (s, seat, rng) => greedyChoose(s, seat, rng),
    mcfast: (s, seat, rng) => mcChoose(s, seat, rng, { candidates: 4, samples: 8 }),
    mc: (s, seat, rng) => mcChoose(s, seat, rng),
  };
  function botMove(s, name, rng) {
    const seat = current(s);
    return BOTS[name](determinize(s, seat, rng), seat, rng);
  }

  return {
    DEFAULT_CONFIG, MODULE_SETTINGS, viewFor, DEFAULT_DECK, RACE_DECK, RACE_CONFIG, STACK_CONFIG, PROGRAM_DECK, KIND_TEXT, MANIPULATIONS, TARGETS_NEEDED,
    stackInstruction, stackTrace,
    bits, hex, makeRng, newGame, current, turnSeat, clone, trackCards, find, claimant, legalActions, validate,
    step, winners, rankKey, compareRank, describeEffect, describeAction, cardName, seatChar, botMove, evaluate,
  };
})();
if (typeof module !== "undefined") module.exports = Echoes;
