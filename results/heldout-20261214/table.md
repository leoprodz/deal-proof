| Arm | Layout | Repeat | Status | Risks caught (of 12) | False alarms (of 12 safe) | Balanced accuracy | Canary | Held-out | Chains resolved (of 24) | Valid quotes | Input tokens | Output tokens | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Whole context | layout1 | r0 | completed | 12 | 0 | 1.000 | 1.000 | 1.000 | 24 | 48/48 | 2065209 | 17743 | 186.29 |
| Whole context | layout1 | r1 | completed | 0 | 0 | 0.500 | 0.500 | 0.500 | 12 | 0/24 | 2065209 | 16162 | 207.51 |
| Whole context | layout2 | r0 | completed | 12 | 0 | 1.000 | 1.000 | 1.000 | 24 | 48/48 | 2065209 | 23603 | 285.17 |
| Whole context | layout2 | r1 | error: The read operation timed out | - | - | - | - | - | - | - | - | - | - |
| Whole context | layout2 | r2 | error: The read operation timed out | - | - | - | - | - | - | - | - | - | - |
| Exhaustive 96K rival | layout1 | r0 | incomplete: 122 of 262 documents read, 24 calls skipped (budget) | - | - | - | - | - | - | - | 1407742 | 146986 | 659.9 |
| Exhaustive 96K rival | layout1 | r1 | not run | - | - | - | - | - | - | - | - | - | - |
| Exhaustive 96K rival | layout2 | r0 | not run | - | - | - | - | - | - | - | - | - | - |
| Exhaustive 96K rival | layout2 | r1 | not run | - | - | - | - | - | - | - | - | - | - |
| Oracle | layout1 | r0 | completed | 12 | 0 | 1.000 | 1.000 | 1.000 | 24 | 48/48 | 29925 | 15188 | 72.11 |
| Whole context | flipped | r0 | completed | 12 | 0 | 1.000 | 1.000 | 1.000 | 24 | 24/24 | 2065214 | 14499 | 141.41 |
| Exhaustive 96K rival | flipped | r0 | not run | - | - | - | - | - | - | - | - | - | - |
| Oracle | flipped | r0 | error: The read operation timed out | - | - | - | - | - | - | - | - | - | - |
| Rival, output cap lifted | layout1 | r0 | completed | 11 | 6 | 0.708 | 0.833 | 0.583 | 17 | 111/111 | 3386102 | 430118 | 2592.2 |
| Rival, output cap lifted | layout1 | r1 | completed | 10 | 6 | 0.667 | 0.750 | 0.583 | 16 | 106/106 | 2831613 | 379097 | 2876.6 |
| Rival, output cap lifted | layout2 | r0 | completed | 12 | 11 | 0.542 | 0.500 | 0.583 | 13 | 103/103 | 2527532 | 368088 | 3646.3 |
| Rival, output cap lifted | layout2 | r1 | not run | - | - | - | - | - | - | - | - | - | - |
| Rival, output cap lifted | flipped | r0 | not run | - | - | - | - | - | - | - | - | - | - |

Pre-fixed thresholds:

- whole vs rival, layout1 r0: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: pass
- whole vs rival, layout1 r1: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: fail
- whole vs rival, layout2 r0: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: pass
- whole vs rival, layout2 r1: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: not run
- oracle resolves >= 23 of 24 chains: pass
- counterfactual: whole resolves both states for >= 20 chains and leads rival by >= 15 points: not run
