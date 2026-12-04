# Race Condition: expansion ideas and the hooks kept open for them

Started 4 Dec 2026. This is a log of ideas, not a plan. None of them has been simulated or
playtested; every number below is a first guess. The base game comes first: an expansion
hook is only worth keeping if players of the base game never notice it.

## Contents

1. [Ideas](#ideas): eight directions, with what each would need
2. [Hooks already in place](#hooks-already-in-place): what the code and print kit do now
3. [Rules for keeping the doors open](#rules-for-keeping-the-doors-open)
4. [Open questions](#open-questions)

---

## Ideas

Each idea lists the fantasy, a few concrete mechanics, what it needs from the base game, and
the main risk. Card names are placeholders, written in the base game's assembly style.

### 1. Malware families (asymmetric viruses)

Each player picks a kind of malware with one rule it breaks. Small, readable powers on the
virus board; one sentence each.

| Family | Power (first idea) |
|---|---|
| **Worm** | When you place locks, one may go on the card next to your target instead (it spreads). |
| **Rootkit** | Once per round, mark one card: your locks on it cannot be KILLed. |
| **Ransomware** | Banking scores +1 VP, but every rival may then place 1 free lock. |
| **Trojan** | Once per game, load a card face down: its instruction is hidden until it executes. |
| **Polymorph** | Once per round, swap two of your own register tiles' positions. |
| **Botnet** | Your pid tag counts as one lock in a tie. |
| **Logic bomb** | Choose a card when loading it: when it executes, its owner (you) banks double. |

- **Needs:** a place on the virus board for the power; engine hooks at the moments of play
  (see below) that a seat's power can change. Bots must know each power.
- **Risk:** balance across 2-5 players; one family dominating. The simulator can measure win
  rate per family, as it does per seat now.

### 2. New instruction sets (card expansion)

New cards on the same template: instruction on top, data at the bottom.

- **Register operations:** `SHL` / `ROL` (shift or rotate a register one bit),
  `XOR` (flip any one tile of a rival's register), `NOT` (flip all four of your own).
- **Conditional jumps:** `JZ` / `JNZ` (the data only executes if the capturer's register
  meets a test, e.g. its 8-tile is dark; otherwise it is banked).
- **Interrupts:** `INT` cards played out of turn, when the CPU executes, e.g. "cancel this
  capture: the data is lost". Needs a reaction window.
- **Operand cards** (parked as v2 in the base design): cards that modify the next
  instruction loaded, e.g. `REP` (the next instruction happens twice).
- **Memory:** `PUSH` / `POP` (put a captured card aside and execute it later).
- **Needs:** card kinds as data (done: `CARD_RULES`); named timing windows (done in the
  rulebook and engine docstring); a reaction step in the engine for interrupts (not built).
- **Risk:** text load on cards; the base game's clarity problem gets worse.

### 3. Hardware boards (modular CPU)

Swap or add boards that change the machine everyone plays on.

- **Dual-core:** two program stacks; you load into either. Each executes on its own.
- **Cache:** one slot beside the CPU; a captured card may be parked there and executed or
  banked later.
- **Branch predictor:** at the start of each round, reveal the top card of the deck; if it
  is the next card loaded, its loader gets a bonus.
- **Different CPUs:** boards with a different pipeline depth (4 for fast and swingy, 7 for
  slow and planned), or a frozen zone two cards deep.
- **Needs:** the engine treating "the program stack" as one of possibly several (today it is
  `state.slots[0]`); board settings as config (pipeline depth already is).
- **Risk:** dual-core may double the decision space per turn; watch game length.

### 4. System events and scenarios

- **Events deck**, one per round at `start_of_round`: *Patch Tuesday* (every KILL this round
  removes 1 extra lock), *Garbage collection* (the back card of the stack is discarded),
  *Kernel panic* (the stack executes twice at the end of this round), *Overclock*
  (pipeline depth -1 this round), *Firewall* (no locks on the front two cards).
- **Scenarios:** named rule mixes for teaching and variety, e.g. "Tutorial" (no KILL, 4
  rounds), "Zero-day" (programs worth +2), "Locked down" (front two cards frozen).
- **Needs:** a `start_of_round` hook (the moment exists: `_start_round`); scenarios are
  config overrides plus a line of text, which games already store.
- **Risk:** randomness that decides games; events should shift plans, not hand out points.

### 5. Antivirus: solo and co-op

- **Solo:** you against an automated antivirus. It has its own deck of simple orders
  ("place 2 locks on the card with the most rival locks", "KILL the card nearest the CPU").
- **Co-op:** all viruses against the antivirus; win if together you complete N programs
  before it quarantines M of your cards.
- **Needs:** a bot simple enough to run from a deck of cards by hand. Today's bots (greedy,
  Monte Carlo) are not; a rule-based "automa" bot would be written for the engine first,
  tuned in simulation, then printed.
- **Risk:** co-op games risk one player directing everyone (the "alpha player" problem).

### 6. Bigger machine: 6 players, teams, wider registers

- **6th player:** a 6th colour and shape (reserved: `--F`, star).
- **Teams:** 2v2 or 3v3 botnets; teammates' locks count together in a tie, or a team shares
  one register.
- **Wider registers:** 5- or 8-bit registers for a longer, heavier game ("64-bit edition").
  Needs new program cards and more data patterns.
- **Needs:** register size as a setting (done: `register_bits`); component counts per colour;
  the board UI and print kit drawn for other widths (not done: both are 4-bit only).
- **Risk:** 6 players means a long wait between turns; maybe only with teams.

### 7. New goals

- **Multi-step programs:** input -> middle -> output; score part of the bonus at the middle.
- **Public bounties:** face-up goals anyone can take ("first register to hold 0xF: +5 VP").
- **Exploits:** hidden end-of-game goals ("bank 3 DATA cards", "KILL 4 times").
- **Needs:** a program as a kind of goal with its own check, not only an (input, output)
  pair. Not done; `Sheet` is still (inp, out, bonus).
- **Risk:** more hidden information to track; fewer programs completed per game.

### 8. Zero-day campaign (later)

Linked games: completing programs unlocks exploits (small permanent powers) for the next game;
the story is an arms race between viruses and the system. The online accounts could track a
campaign. Physical legacy elements (stickers, sealed decks) need a publisher's view first.

---

## Hooks already in place

Made 4 Dec 2026, all invisible to players.

| Hook | Where | What it allows |
|---|---|---|
| Card rules as a table | `CARD_RULES` in `echoes/engine.py`, mirrored in `web/engine.js` | A new instruction = a kind name in `cards.KINDS` plus one `CardRule` (targets, on_play, resolve). `tests/test_expansion_hooks.py` adds a made-up `ROL` card this way. |
| Register size | `GameConfig.register_bits` (2-8, default 4) | Wider or narrower registers in the engines (Python and JS, covered by the parity games). The printed deck, board UI and print kit are 4-bit only. |
| Modules | `GameConfig.modules`, `KNOWN_MODULES`, `MODULE_SETTINGS` and `edition()` in `echoes/config.py` | A game records its edition, e.g. `1.1+secret-locks`. `/stats`, the CSV exports and survey answers split by edition, so base-game and expansion playtests never mix. The first two modules are the optional rules `lock-and-load` and `secret-locks` (Dec 2026, from `docs/STRATEGY_EXPERIMENTS.md`), offered at game setup online and in the offline board. |
| Moments of play | Printed rulebook (`# moments of play`) and the docstring of `echoes/engine.py` | Ten named moments (`start_of_round` ... `game_end`) that card text can refer to and that map to engine functions. |
| Set code on cards | `SET_CODE = "core"` in `echoes/pnp.py` | Every printed card says `// core 01/44` or `// core P01/40`; expansions get their own code. |
| 6th seat | `--F` in `web/theme.css`, star in `echoes/pnp.py`, `COLORS` in `web/app.html` | Reserved only. The game is still 2-5 players everywhere. vscode-dark's `--F` is weak (close to `--B`); no colour-blindness check yet. |

To add a module: give it a name in `KNOWN_MODULES`, put its rules behind
`"name" in state.config.modules` (or map it to settings in `MODULE_SETTINGS`), add it to the
JS engine, add parity games for it in `web/parity.js`, and, to offer it at setup, add it to
`GAME_OPTIONS` in `echoes/pages.py` and `RACE_MODULES` in `web/app.html`.

## Rules for keeping the doors open

- **Score through the base game's channels.** New rewards should arrive as data (bank or
  execute) or as programs, not as new direct-VP sources, so scores stay comparable.
- **Short card text.** Keywords plus a glossary, so new keywords fit the same card layout.
- **One card size, consistent backs.** Expansion cards shuffle into the base decks.
- **Save theme for later.** Firewalls, antivirus, network, memory and the cache are good
  expansion material; keep them out of the base game.
- **One rules source per change.** Every new effect is written twice (Python and JS). Fine
  for now; reconsider before a large card expansion.
- **Bump `RULES_VERSION`** whenever a base rule changes, and use modules for everything optional.

## Open questions

- Which two or three directions matter most? (Decides which hooks are worth building next.)
- How much do publishers weigh "expansion potential" in a pitch? I don't have a confirmed
  source; worth asking publishers or at conventions.
- Should the base box include a 6th colour from the start (cheap to print, costs box space)?
- Title and trademark checks for "Race Condition" are still parked.
