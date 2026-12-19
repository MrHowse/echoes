# Race Condition v2 · Code stack

[Play online](https://rc.zombuzz.com/) and choose **Set up solo vs 3 bots**, then **create_game()**.
Open the seat A link. To compare, create another game with the same seats and choose
**Race Condition v1 · Locks**. Both versions are also available offline under **new_game()**.
The design stats page uses version **2.0** for the code stack and **1.1** for the current
[original rules](RACE_CONDITION.md).

## How to play

Two to five players share a CPU. Your register is public. Your program tells you the
secret output you need. The four positions have values 8, 4, 2 and 1. A lit bit in
a delivery flips that position in your register when you apply it. **Need** shows
the exact delivery that would finish your program.

Start with five cards. The leader goes first in both passes. A random seat starts
the first round. The starting seat for tied scores rotates each round.
Your memory address and neighbour stay fixed.

1. **Load** one card into the next seat's address. The last letter sends to A. You can
   send something useful and plan to steal it back.
2. **Patch** with a different card. Try the opcodes and addresses in the preview, then
   push one instruction. Everyone can see code once it is pushed.
3. **Run** the stack from the last patch to the first. Each instruction reads the
   current values, so one patch can change the result of several earlier plays.
4. **Decide** whether to apply your delivery or discard it and keep your register.
   Complete the program to score 4 VP for a one-bit challenge or 8 VP for a two-bit
   challenge. Start a new program at its input. Refill hands before the next round.

| Instruction | What it does |
| --- | --- |
| `XOR [C], 0x2` | Use any card's value as a mask to flip the lit bits at one address. |
| `XCHG [A], [C]` | Use an XCHG card to swap your own value at A with C's. |
| `MOV [A], [C]` | Use a MOV card to overwrite A with a copy of C. Any two distinct addresses work. |
| `NOP` | Spend any card to leave the current code alone. |

Only programs pay points. After six rounds, most VP wins. If tied, the player with
more programs wins. Then compare the rounds of each player's last completion. Earlier
wins. Work backwards through previous completions until there is a difference.
Players with identical records share the win.

### Try a repair

You are A with register `0x3` and target `0x7`. You need `0x4`. B has pushed an
exchange with A, then C pushed an exchange with B. If you use NOP, A gets `0x6`.
Fix it by flipping a bit at **C**. Read down the table in execution order.

| Code | A | B | C |
| --- | --- | --- | --- |
| Loaded inputs | 4 | 1 | 6 |
| A pushes last · `XOR [C], 0x2` | 4 | 1 | 4 |
| C · `XCHG [C], [B]` | 4 | 4 | 1 |
| B · `XCHG [B], [A]` | **4** | 4 | 1 |

The two exchanges bring C's repaired value to you. Applying it gives `0x3 XOR 0x4 = 0x7`
and scores 4 VP. The board tracks where each delivery came from even when values are equal.

## Simulation results

Run these from the project root with Python 3.12.

```sh
python3 -m echoes.sim --compare --players 2,3,4,5 --games 1000 --workers 4 --seed 17
python3 -m echoes.sim --v2 --players 4 --seats greedy,greedy,random,random --games 400 --workers 4 --seed 512
```

The comparison uses greedy bots for 1,000 games per edition at each player count,
8,000 games in total. The editions use the same seed schedule and different decks.
Programs are averages per player per game. Shared wins are measured after all tiebreaks.

| Players | v1 programs | v2 programs | v1 shared | v2 shared | v2 rerouted | v2 applied |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 1.25 | 1.74 | 0.6% | 2.2% | 47.4% | 55.1% |
| 3 | 1.29 | 1.78 | 1.9% | 2.3% | 59.3% | 55.2% |
| 4 | 1.40 | 1.82 | 2.0% | 3.1% | 64.7% | 56.1% |
| 5 | 1.46 | 1.94 | 3.3% | 3.6% | 68.0% | 58.2% |

Every v2 player received six deliveries. A reroute means the delivery originated at
another address, including copies. A v1 hijack transfers a capture.

### What did the code change?

The simulator replaces one patch at a time with NOP, keeping everyone else's choices
fixed, and runs the stack again. A repair creates an exact match for the author.
A denial removes an exact match for at least one rival. Both can happen on one patch.
These measure opportunities before the apply/discard choice. They cannot establish intent.

| Players | Changed at least one delivery value | Repair | Denial |
| ---: | ---: | ---: | ---: |
| 2 | 81.9% | 23.6% | 19.2% |
| 3 | 84.4% | 23.6% | 19.8% |
| 4 | 84.3% | 23.8% | 21.4% |
| 5 | 84.6% | 25.1% | 21.4% |

At four players, MOV accounted for 41.4% of patches, XCHG 28.7%, XOR 27.7%
and NOP 2.2%. Seat win shares were 23.5%, 25.7%, 25.7% and 25.1%.
47.1% of games ended level on VP. Comparing only the last completion after program
count left 10.2% shared. Comparing earlier completions too reduced that to 3.1%.

In the second run, two greedy and two random bots rotated seats over 400 games.
Each greedy seat averaged 49.6% of the win share and each random seat averaged 0.4%.
The game rewards planning against random play. Human tests still need to establish
how much control players feel when someone else pushes the last instruction.

### Things to watch in human play

- Can you tell which address to patch when your input has already been exchanged?
- Is it satisfying to copy a rival's value, or is MOV too often the obvious choice?
- When your preview changes, does the delivery explanation show you how to respond next round?
- Do close finishes feel fair when the completion rounds decide the winner?
