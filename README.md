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
