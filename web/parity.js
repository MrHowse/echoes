// Record random games from the JS engine for tests/test_parity.py.
//   node web/parity.js > tests/fixtures/parity.json
const E = require("./engine.js");
const VARIANTS = [
  {}, { echo_to_owner: true }, { tie_rule: "owner_then_seat" }, { final_cascade: false },
  { lock_echo_slot: true }, { turn_order: "score" }, { turn_order: "score_final" },
  { turn_pattern: "snake" }, { turn_structure: "hold" }, { track_length: 3, rounds: 7 },
  { cpu_cycle: "turn", pipeline_depth: 4 }, { cpu_cycle: "turn", pipeline_depth: 5, lock_echo_slot: true },
  { preset: "race" }, { preset: "race", sheet_distances: [1, 2], pipeline_depth: 3 },
  { preset: "race", final_cascade: false }, { preset: "race", turn_structure: "hold" },
  { preset: "race", sheet_deck: "all" }, { preset: "race", sheet_distances: [2, 3] },
  { preset: "race", sheet_deck: "all", register_bits: 5, sheet_distances: [2, 3] },
  { preset: "race", modules: ["lock-and-load"] }, { preset: "race", modules: ["secret-locks"] },
  { preset: "race", modules: ["lock-and-load", "secret-locks"] },
];
const games = [];
let g = 0;
for (const variant of VARIANTS) {
  for (let n = 2; n <= 5; n++) {
    for (let rep = 0; rep < 3; rep++, g++) {
      const rng = E.makeRng(1000 + g);
      rng.trace = [];
      const { preset, ...rest } = variant;
      const cfg = preset === "race" ? { ...E.RACE_CONFIG, ...rest } : rest;
      const s = E.newGame(n, cfg, 1000 + g, { rng });
      const bot = E.makeRng(5000 + g);
      const actions = [];
      while (!s.gameOver) {
        // mix of random and greedy so commits/manipulations both get exercised
        const a = bot.random() < 0.5 ? E.botMove(s, "random", bot) : E.botMove(s, "greedy", bot);
        actions.push({ kind: a.kind, card: a.card, targets: a.targets, ...(a.extra ? { extra: a.extra } : {}) });
        E.step(s, a);
      }
      games.push({ n, config: variant, shuffles: rng.trace, actions, log: s.log.slice(1),
                   vps: s.players.map((p) => p.vp), programs: s.players.map((p) => p.programs),
                   winners: E.winners(s) });
    }
  }
}
process.stdout.write(JSON.stringify(games));
