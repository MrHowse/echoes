# Contested Echoes (working title)

Digital-first prototype of a board game about contested future actions.
Pure Python, standard library only (pytest for tests); tested on Python 3.13. See DESIGN.md.

```bash
python -m echoes.play --seats human,greedy,greedy,greedy     # play in the terminal
python -m echoes.play --seats human,human,greedy             # hot-seat
python -m echoes.sim --games 300 --players 2,3,4,5          # balance report
python -m echoes.sim --players 4 --echo-to-owner             # pure-A variant
python -m echoes.sim --players 4 --set final_cascade=false   # any config switch
python -m pytest -q
```

Layout: `echoes/cards.py` (card data), `config.py` (rule switches), `state.py`,
`engine.py` (rules), `bots.py`, `sim.py`, `play.py`, `tests/`.

## Browser version

`web/engine.js` is a JavaScript port of the engine and bots; `web/app.html` is the
board. `python web/build.py` inlines them into `web/dist/contested-echoes.html`
(open it in any browser). After any rule change, update both engines and re-record
the parity fixtures: `node web/parity.js > tests/fixtures/parity.json`, then pytest.

Look: every page (board, guide, server pages) shares `web/theme.css` and `web/theme.js`:
editor colour themes (GitHub, Solarized, VS Code, Xcode light) chosen per browser, and the
Monaspace fonts (Neon, Radon for comments; SIL OFL, `web/fonts/OFL.txt`) with code ligatures.
Pages carry a `<!--theme--><!--/theme-->` marker that `python web/build.py` (and the server)
fills with the theme and the fonts inlined, so each built page stays a single file. The build
also refreshes the theme inside `docs/guide/race-condition-guide.html`.

## Workshop

`python -m echoes.workshop --games 100 --players 4,5 --bot mcfast` compares the
turn-order variants in one table (see the docstring for how to read seat skew).

## Online play

`echoes/server.py` hosts Race Condition games for players on different machines,
live or a move a day. Standard library only.

```bash
python -m echoes.server --host 0.0.0.0 --port 8000 --password CHANGE-ME --public-url https://games.example.org
```

- Open `/`, choose each seat (human, a bot or empty) and names, enter the password,
  and you get an admin page with one private link per seat. Send each player their
  own link privately: whoever holds a seat's link plays that seat.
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
