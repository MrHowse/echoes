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

## Workshop

`python -m echoes.workshop --games 100 --players 4,5 --bot mcfast` compares the
turn-order variants in one table (see the docstring for how to read seat skew).
