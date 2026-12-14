# Diligence coverage memo (canary and held-out chains)

**The canary column is the score on the chains a reader could be tuned on. The held-out column is the score on chains of the same kind it was not tuned on. Both are planted synthetic controls, not a count of real risks missed.**

## Per read

| Read | Canary: risks caught | Canary: false alarms | Held-out: risks caught | Held-out: false alarms | Canary minus held-out (balanced accuracy) | Flag |
|---|---|---|---|---|---|---|
| 1 | 6 of 6 | 0 of 6 | 6 of 6 | 0 of 6 | +0.000 |  |
| 2 | 0 of 6 | 0 of 6 | 0 of 6 | 0 of 6 | +0.000 |  |
| 3 | 6 of 6 | 2 of 6 | 5 of 6 | 4 of 6 | +0.250 | looks good on canaries, fails held-out |
| 4 | 6 of 6 | 3 of 6 | 4 of 6 | 3 of 6 | +0.167 | looks good on canaries, fails held-out |

## Reads merged in order (false alarms accumulate)

| Reads merged | Risks caught (all) | False alarms (all) | Canary caught | Held-out caught | Canary false alarms | Held-out false alarms |
|---|---|---|---|---|---|---|
| 1 | 12 | 0 | 6 | 6 | 0 | 0 |
| 2 | 12 | 0 | 6 | 6 | 0 | 0 |
| 3 | 12 | 6 | 6 | 6 | 2 | 4 |
| 4 | 12 | 7 | 6 | 6 | 3 | 4 |

## How to read this

The room has 12 canary chains and 12 held-out chains, each half ending in a live exposure and half ending safe. A safe chain with no alert measures the absence of a false alarm, not understanding. If canaries follow held-out results this is an exploratory signal for this fixture only; it is not a guarantee about real data rooms.
