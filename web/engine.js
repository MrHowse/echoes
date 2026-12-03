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
    tie_rule: "owner_then_fizzle", final_cascade: true, lock_echo_slot: false,
    turn_order: "rotate", turn_pattern: "cycle", turn_structure: "fixed",
  };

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
    const deckSpec = config.deck || DEFAULT_DECK;
    const rng = opts.rng || makeRng(seed);
    const table = buildTable(deckSpec);
    let deck = table.map((_, i) => i);
    rng.shuffle(deck);
    const players = [];
    for (let i = 0; i < numPlayers; i++) {
      players.push({ hand: deck.slice(0, cfg.hand_size), supply: cfg.start_cubes,
                     reserve: cfg.cube_cap - cfg.start_cubes, vp: 0 });
      deck = deck.slice(cfg.hand_size);
    }
    const s = {
      config: cfg, deckSpec, table, players, deck, discard: [],
      slots: Array.from({ length: cfg.track_length + 1 }, () => []),
      pending: [], rng, round: 1, turnInRound: 0, startSeat: 0,
      order: players.map((_, i) => i), tokens: players.map(() => cfg.turns_per_round),
      passed: players.map(() => false), gameOver: false, keepLog: opts.keepLog !== false,
      log: [`New game: ${numPlayers} players, seed ${seed}`],
      stats: { echoes: 0, stolen: 0, fizzled: 0, actions: { play: 0, draw: 0, commit: 0, pass: 0 } },
      lastEvents: [],
    };
    return s;
  }

  const L = (s) => s.config.track_length;
  const seatChar = (i) => String.fromCharCode(65 + i);
  const cardName = (s, c) => `${s.table[c].name}#${c}`;
  const mod = (a, n) => ((a % n) + n) % n;

  function current(s) {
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
    d.rng = makeRng(rng.int(2 ** 31));
    return d;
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

  function openCards(s) {
    const out = [];
    s.slots.forEach((slot, si) => slot.forEach((tc) => {
      if (!(s.config.lock_echo_slot && si === L(s))) out.push(tc.card);
    }));
    return out;
  }

  function legalActions(s) {
    if (s.gameOver) return [];
    const cfg = s.config;
    const seat = current(s);
    const me = s.players[seat];
    const onTrack = trackCards(s).map((tc) => tc.card);
    const open = openCards(s);
    const actions = [];
    const seen = new Set();
    for (const card of me.hand) {
      const ct = s.table[card];
      if (seen.has(ct.name)) continue;
      seen.add(ct.name);
      const stake = cfg.auto_stake && me.supply > 0 ? 1 : 0;
      if (ct.kind === "rally") {
        actions.push({ kind: "play", card, targets: [] });
        const avail = Math.min(cfg.rally_cubes, me.supply - stake);
        if (avail > 0) for (const p of placements(open.concat([card]), avail)) actions.push({ kind: "play", card, targets: p });
      } else if (MANIPULATIONS.includes(ct.kind)) {
        const need = TARGETS_NEEDED[ct.kind];
        const pool = ct.kind === "sabotage" ? open : onTrack;
        if (pool.length < need) continue;
        for (const t of combinations(pool, need)) actions.push({ kind: "play", card, targets: t });
      } else {
        actions.push({ kind: "play", card, targets: [] });
      }
    }
    if (me.hand.length < cfg.hand_limit && (s.deck.length || s.discard.length)) actions.push({ kind: "draw", card: null, targets: [] });
    if (me.supply > 0 && open.length) {
      for (const p of placements(open, Math.min(cfg.commit_cubes, me.supply))) actions.push({ kind: "commit", card: null, targets: p });
    }
    if (!actions.length || cfg.turn_structure === "hold") actions.push({ kind: "pass", card: null, targets: [] });
    return actions;
  }

  /** Check a requested action; returns the canonical action or an error string. */
  function validate(s, want) {
    const legal = legalActions(s);
    const key = (ts) => ts.slice().sort((a, b) => a - b).join(",");
    if (want.kind === "play") {
      const name = s.table[want.card] && s.table[want.card].name;
      if (!s.players[current(s)].hand.includes(want.card)) return "That card is not in your hand.";
      const ok = legal.find((a) => a.kind === "play" && s.table[a.card].name === name && key(a.targets) === key(want.targets));
      return ok ? { kind: "play", card: want.card, targets: ok.targets.map((t) => (t === ok.card ? want.card : t)) } : "Not a legal play with those targets.";
    }
    const ok = legal.find((a) => a.kind === want.kind && key(a.targets) === key(want.targets || []));
    return ok || "Not legal right now.";
  }

  // ---- mutation ------------------------------------------------------------
  function log(s, msg) { if (s.keepLog) { s.log.push(msg); s.lastEvents.push(msg); } }

  function describeAction(s, a) {
    if (a.kind === "play") {
      const t = a.targets.map((c) => cardName(s, c)).join(", ");
      return `play ${cardName(s, a.card)}` + (t ? ` -> ${t}` : "");
    }
    if (a.kind === "commit") return "commit cubes on " + a.targets.map((c) => cardName(s, c)).join(", ");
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
    s.stats.actions[a.kind] += 1;
    log(s, `R${s.round} ${seatChar(seat)}: ${describeAction(s, a)}`);
    if (a.kind === "play") {
      const idx = me.hand.indexOf(a.card);
      if (idx < 0) throw new Error("card not in hand");
      const ct = s.table[a.card];
      me.hand.splice(idx, 1);
      const tc = { card: a.card, owner: seat, cubes: s.players.map(() => 0) };
      if (cfg.auto_stake && me.supply > 0) { me.supply -= 1; tc.cubes[seat] = 1; }
      s.slots[0].push(tc);
      applyEffect(s, seat, ct.now);
      if (ct.kind === "rally") for (const t of a.targets) place(s, seat, t);
      else if (MANIPULATIONS.includes(ct.kind)) s.pending.push({ seat, card: a.card, kind: ct.kind, targets: a.targets.slice() });
    } else if (a.kind === "draw") {
      draw(s, seat, cfg.draw_count);
    } else if (a.kind === "commit") {
      for (const t of a.targets) place(s, seat, t);
    } else if (a.kind !== "pass") throw new Error(`unknown action ${a.kind}`);

    if (cfg.turn_structure === "hold") { advanceHold(s, seat, a.kind !== "pass"); return; }
    s.turnInRound += 1;
    if (s.turnInRound >= cfg.turns_per_round * s.players.length) endRound(s);
  }

  function advanceHold(s, seat, acted) {
    const n = s.players.length;
    if (acted) { s.tokens[seat] -= 1; s.passed = s.players.map(() => false); }
    else s.passed[seat] = true;
    if (s.players.every((_, i) => s.passed[i] || s.tokens[i] === 0)) { endRound(s); return; }
    s.turnInRound += 1;
    while (s.tokens[current(s)] === 0 || s.passed[current(s)]) s.turnInRound += 1;
  }

  function resolveManipulations(s) {
    const Ln = L(s);
    for (const pm of s.pending) {
      const locs = pm.targets.map((t) => find(s, t));
      if (locs.some((l) => !l)) { log(s, `  ${cardName(s, pm.card)} fizzles (target gone)`); continue; }
      if (pm.kind === "delay" || pm.kind === "rush") {
        const [si, i] = locs[0];
        const ns = pm.kind === "delay" ? Math.max(0, si - 1) : Math.min(Ln, si + 1);
        if (ns !== si) { const tc = s.slots[si].splice(i, 1)[0]; s.slots[ns].push(tc); }
        log(s, `  ${cardName(s, pm.card)}: ${cardName(s, pm.targets[0])} slot ${si} -> ${ns}`);
      } else if (pm.kind === "swap") {
        const [[s1, i1], [s2, i2]] = locs;
        const a = s.slots[s1][i1], b = s.slots[s2][i2];
        s.slots[s1][i1] = b; s.slots[s2][i2] = a;
        log(s, `  ${cardName(s, pm.card)}: swapped ${cardName(s, a.card)} and ${cardName(s, b.card)}`);
      } else if (pm.kind === "sabotage") {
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
    }
    s.pending = [];
  }

  function echoLastSlot(s) {
    const Ln = L(s);
    for (const tc of s.slots[Ln]) {
      const ct = s.table[tc.card];
      const who = claimant(tc, s);
      s.stats.echoes += 1;
      if (who === null) { s.stats.fizzled += 1; log(s, `  ECHO ${cardName(s, tc.card)}: tied, fizzles`); }
      else {
        if (who !== tc.owner) s.stats.stolen += 1;
        log(s, `  ECHO ${cardName(s, tc.card)} -> ${seatChar(who)}` +
          (who !== tc.owner ? ` (stolen from ${seatChar(tc.owner)})` : "") + `: ${describeEffect(ct.echo)}`);
      }
      tc.cubes.forEach((n, seat) => { s.players[seat].supply += n; });
      s.discard.push(tc.card);
      if (who !== null) applyEffect(s, who, ct.echo);
    }
    s.slots[Ln] = [];
  }

  function shift(s) {
    for (let i = L(s); i > 0; i--) s.slots[i] = s.slots[i - 1];
    s.slots[0] = [];
  }

  function endRound(s) {
    log(s, `-- End of round ${s.round} --`);
    resolveManipulations(s);
    echoLastSlot(s);
    shift(s);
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
    log(s, `-- Round ${s.round}: order ` + s.order.map(seatChar).join(" ") + " --");
  }

  function endGame(s) {
    if (s.config.final_cascade) {
      log(s, "-- Final cascade --");
      for (let i = 0; i < L(s); i++) { echoLastSlot(s); shift(s); }
    } else {
      for (const tc of trackCards(s)) {
        tc.cubes.forEach((n, seat) => { s.players[seat].supply += n; });
        s.discard.push(tc.card);
      }
      s.slots = Array.from({ length: L(s) + 1 }, () => []);
    }
    s.gameOver = true;
    log(s, "Final: " + s.players.map((p, i) => `${seatChar(i)} ${p.vp} VP`).join(", "));
  }

  function winners(s) {
    let best = null;
    s.players.forEach((p) => { const k = [p.vp, p.supply]; if (!best || k[0] > best[0] || (k[0] === best[0] && k[1] > best[1])) best = k; });
    return s.players.map((p, i) => i).filter((i) => s.players[i].vp === best[0] && s.players[i].supply === best[1]);
  }

  // ---- bots (mirror echoes/bots.py) ----------------------------------------
  function randomAction(s, rng) {
    const acts = legalActions(s);
    const kinds = [...new Set(acts.map((a) => a.kind))].sort();
    const k = rng.choice(kinds);
    return rng.choice(acts.filter((a) => a.kind === k));
  }

  const W = { cube: 0.6, card: 0.8, echo: 0.8, echo_cube: 0.6, echo_card: 0.7 };
  function evaluate(s, seat, previewManips = true) {
    if (s.gameOver) {
      const vps = s.players.map((p) => p.vp);
      return 100 * (vps[seat] - Math.max(...vps.filter((_, i) => i !== seat)));
    }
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
        value[who] += W.echo * (e.vp + W.echo_cube * e.cubes + W.echo_card * e.draw);
      }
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
    mc: (s, seat, rng) => mcChoose(s, seat, rng),
  };
  function botMove(s, name, rng) {
    const seat = current(s);
    return BOTS[name](determinize(s, seat, rng), seat, rng);
  }

  return {
    DEFAULT_CONFIG, DEFAULT_DECK, KIND_TEXT, MANIPULATIONS, TARGETS_NEEDED,
    makeRng, newGame, current, clone, trackCards, find, claimant, legalActions, validate,
    step, winners, describeEffect, describeAction, cardName, seatChar, botMove, evaluate,
  };
})();
if (typeof module !== "undefined") module.exports = Echoes;
