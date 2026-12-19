# Race Condition

[Play online](https://rc.zombuzz.com/) or open `web/app.html` locally.
New browser games default to **v2 · Code stack**. Choose **v1 · Locks** or
**Contested Echoes (classic)** in setup to play the earlier versions.
See [the v2 rules and simulation results](docs/RACE_CONDITION_V2.md).

Digital-first prototype of a board game about contested future actions.
Pure Python, standard library only (pytest for tests); tested on Python 3.13. See DESIGN.md.

```bash
python -m echoes.play --seats human,greedy,greedy,greedy     # play in the terminal
python -m echoes.play --seats human,human,greedy             # hot-seat
python -m echoes.sim --games 300 --players 2,3,4,5          # balance report
python -m echoes.sim --compare --games 1000 --seed 17 --workers 4  # v1 and v2
python -m echoes.sim --v2 --players 4 --games 100           # v2 only
python -m echoes.sim --players 4 --echo-to-owner             # pure-A variant
python -m echoes.sim --players 4 --set final_cascade=false   # any config switch
python -m pytest -q
```

Layout: `echoes/cards.py` (card data), `config.py` (rule switches), `state.py`,
`engine.py` (rules), `bots.py`, `sim.py`, `play.py`, `tests/`.

## Browser version

`web/engine.js` is a JavaScript port of the engine and bots. The online server
and `python web/build.py` both use `inline_board()` to bundle it with `web/app.html`.
The build writes a standalone copy to `web/dist/contested-echoes.html`
(open it in any browser). After any rule change, update both engines and re-record
the parity fixtures: `node web/parity.js > tests/fixtures/parity.json`, then pytest.

Look: every page (board, guide, server pages) shares `web/theme.css` and `web/theme.js`:
editor colour themes (GitHub, Solarized, VS Code, Xcode light) chosen per browser, and the
Monaspace fonts (Neon, Radon for comments; SIL OFL, `web/fonts/OFL.txt`) with code ligatures.
Pages carry a `<!--theme--><!--/theme-->` marker that `python web/build.py` (and the server)
fills with the theme and the fonts inlined, so each built page stays a single file. The build
also refreshes the theme inside the pages in `docs/guide/`.

Friends helping with the design: start with `docs/guide/welcome.html` (open it in a browser):
the game, rules decisions and their evidence, playtest results, pain points and open questions,
as of 6 Dec 2026.

## Print and play (v1)

Ready-made PDFs are in `print/`, in A4 and US Letter (`-a4` / `-letter`):

- `race-condition-cards-*.pdf`: **double-sided, flip on the long edge.** 44 instruction cards,
  40 program cards, 5 player aids (63 x 88 mm, poker size) and a sheet of tokens (register
  tiles, locks, pid tags, markers). Sheet 1 is a duplex alignment test; print it first.
- `race-condition-boards-*.pdf`: single-sided. Five virus boards, the CPU board, the tracks.
- `race-condition-rules-*.pdf`: the rulebook, with setup for the physical pieces and
  printing tips at the end.

Print at 100% (actual size). Light ink: white paper, coloured text and outlines.
`python -m echoes.pnp` rebuilds them from `echoes/pnp.py` (HTML in `web/dist/pnp/`, PDFs
via Node and Playwright with `web/pnp_pdf.js`); `--html-only` skips the PDFs so you can
print the HTML from a browser (margins: none, background graphics: on).

The digital game deals from the same 40 program cards as the printed deck (`PROGRAM_DECK` in
`echoes/cards.py`, mirrored in `web/engine.js`); see `docs/RACE_CONDITION.md`.

## Expansions

`docs/EXPANSIONS.md` logs expansion ideas (malware families, new instructions, hardware
boards, events, solo/co-op, 6 players and wider registers, new goals, a campaign) and the
hooks kept open for them: card rules as a table (`CARD_RULES`), `register_bits`, expansion
modules recorded with each game, named moments of play, a set code on printed cards and a
reserved 6th seat colour.

## Workshop

`python -m echoes.workshop --games 100 --players 4,5 --bot mcfast` compares the
turn-order variants in one table (see the docstring for how to read seat skew).

## Online play

`echoes/server.py` hosts Race Condition games for players on different machines,
live or a move a day. Standard library only.

```bash
python -m echoes.server --host 0.0.0.0 --port 8000 --password CHANGE-ME --public-url https://games.example.org
```

- Open `/`, choose each seat (human, a bot or empty) and names, and you get an admin
  page with one private link per seat. Signed-in players create games without the
  password; anyone else enters it. Send each player their own link privately: whoever
  holds a seat's link plays that seat, with or without an account.
- `/rules/v2` covers the code stack. `/rules` serves the v1 rules and strategy guide
  (`docs/guide/race-condition-guide.html`). Each board opens its rules in a new tab.
- The server runs the rules. Each browser receives only its own hand and program
  sheet; other hands, other programs, the deck order and the seed never leave the
  server. Every move is checked against the legal moves.
- Bots move on the server (`--bot-delay` seconds apart). Moves are pushed to every
  open page (Server-Sent Events); pages reconnect on their own.
- Games are saved to `--data` (default `games/`) as seed + move list after every
  move and replayed when the server restarts. Back up that folder; it holds the
  seat links.
- Plain HTTP only. Put it behind a reverse proxy or a host that provides HTTPS
  before using it over the internet: links in plain HTTP can be read in transit.
  `--public-url` makes the admin page print links with your public address.
- `PORT`, `RACE_PASSWORD` and `RACE_PUBLIC_URL` can be set as environment variables
  instead of flags.

### Running it on a small server (e.g. a Raspberry Pi)

Needs Python 3.11 or newer and nothing else (tested on 3.11 and 3.13).
`deploy/race-condition.service` runs it as a systemd user service listening on 127.0.0.1;
the commands are at the top of that file. Settings live in `~/.config/race-condition.env`
(template: `deploy/race-condition.env.example`): the password for creating games, the public
address, the port and the optional notification settings. Put a Cloudflare Tunnel (or
another reverse proxy with HTTPS) in front of it. Live updates use Server-Sent Events with
a keep-alive at least every 20 seconds, so proxies with an idle timeout keep the connection open.
Do not put a login page (such as Cloudflare Access) in front of the whole site: players open
their seat links without an account.

### Accounts, stats and playtesting

Accounts are optional: seat links work for guests. An account keeps a player's games on the
home page and counts them in the stats.

- **First account:** open `/setup` and enter the server password (`RACE_PASSWORD`). That
  account is the admin. `/setup` closes once any account exists.
- **More accounts:** invite only. On `/admin` the admin makes a one-use invite link (valid
  7 days) and sends it privately. The same page makes password-reset links (valid 48 hours;
  a reset signs the account out everywhere), switches accounts off and cancels invites.
- **Seats on accounts:** name a seat `@username` when creating a game to put it on that
  account. A signed-in player opening a guest seat's link can press `claim_seat()` instead.
- **Stats:** `/me` (your games, wins, VP, programs, hijacks) and `/leaderboard` for signed-in
  players. `/stats` is the designer page for admins: wins by seat position, humans vs each
  bot, card use and hijack rates, what turns are spent on, game length, survey answers and
  comments. Pick a rules version at the top: `RULES_VERSION` in `echoes/config.py` is stored
  with each game (`1.0` = games before the 40-card printed deck, `1.1` = with it), so a rules
  change starts a fresh set of numbers. Raise it whenever the rules change. Games with
  expansion modules switched on are kept apart the same way (`1.1+events`; see
  `docs/EXPANSIONS.md`).
- **Playtest survey:** when a game ends, each human seat's page offers a short survey (fun and
  rule clarity 1-5, length, play again, what was confusing, comments). Guests can answer; the
  answer is saved under the seat's account if it has one. Answers can be changed later.
- **Exports** (admins): `/export/seats.csv` (one row per seat per finished game),
  `/export/surveys.csv` and `/export/games.json` (finished games with seed and every move, to
  replay in the engine). Unfinished games are never exported, so no hidden card leaves the server.
- **Storage and security:** accounts live in `race.db` (SQLite) in the `--data` folder; back it
  up with the games. Passwords are hashed with scrypt; session cookies, invite and reset links
  are stored only as hashes. Sign-in pauses for 15 minutes after 8 wrong passwords for a username.
  Posts from other sites are refused. Use HTTPS (the session cookie is marked Secure when
  `--public-url` starts with `https://`).

### Automatic updates

`deploy/update.sh` with `deploy/race-condition-update.timer` keeps a server on the latest
`main`: every 5 minutes it fetches `origin/main`; if there is a new commit, it runs the test
suite on it in a separate git worktree and, only if the tests pass, moves the checkout to it
and restarts the service. A commit that fails is logged and skipped until a newer one arrives.
Games carry on across the restart. It needs pytest (`sudo apt install python3-pytest` on
Raspberry Pi OS / Debian) and refuses to touch a checkout with local changes or local commits.
Install commands are at the top of `deploy/race-condition-update.service`; see what it did with
`journalctl --user -u race-condition-update -n 20`. So: work on `dev`, and merging to `main` is
deploying.

### Turn notifications (slow games)

Each player sets these up on their own seat page under `// notify me when it's my turn`:

- **Browser alert:** a desktop notification and sound when their turn starts while the game
  tab is open in the background. Needs HTTPS (or localhost). Phones generally need email or ntfy.
- **Email** (if the server has a mail account) and **ntfy** push (free ntfy app; the page makes
  a long random topic to subscribe to). If it has been a player's turn for `--notify-delay`
  minutes (default 3) and they have not had the game open for that long, the server sends one
  message with their seat link, plus one reminder after `--remind-after` hours (default 24,
  0 = none). Players who still have the page open are not messaged. Absent players also get the
  result when the game ends. `send_test()` checks the set-up (once a minute at most).

```bash
RACE_SMTP_PASSWORD='...' python -m echoes.server --host 0.0.0.0 --password CHANGE-ME \
  --public-url https://games.example.org \
  --smtp-host smtp.example.org --smtp-port 587 --smtp-user games@example.org \
  --smtp-from "Race Condition <games@example.org>"
```

- Email is off unless `--smtp-host` and `--smtp-from` are set. `--smtp-security` is `starttls`
  (port 587, default), `ssl` (port 465) or `none` (a local relay). The password is read only
  from the `RACE_SMTP_PASSWORD` environment variable, never a flag. Every `--smtp-*` flag also
  has a `RACE_SMTP_*` environment variable. Check your mail provider's documentation for its
  SMTP host and port; many require an app password rather than the account password.
- ntfy uses the public `https://ntfy.sh` by default; `--ntfy-server https://ntfy.example.org`
  points at a self-hosted one and `--ntfy-server ''` turns ntfy off. On ntfy.sh anyone who knows
  a topic name can read it, and each message carries the player's seat link, so topics must stay
  private (the page's random topics are 21 characters).
- Players' email addresses and topics are stored in the game files in `--data`, are shown only
  on that player's own page, and are never written to the server log.
- Links in messages use `--public-url`, or else the address the game was created from.
