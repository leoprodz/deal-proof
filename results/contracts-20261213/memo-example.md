# Diligence coverage memo

**This score measures planted controls. It is not a count of real risks missed, and we have not shown that one predicts the other.**

## The room

- Size: 166 files, about 2,435,749 tokens (estimated from characters, not API-reported), 12 planted two-document risks and 6 decoys added by code, seed 20261213.
- Reads: 5 whole-room reads with the same prompt.

## Planted risks recovered, per read and merged

| Read | Planted risks caught | Merged so far | Decoys flagged |
|---|---|---|---|
| 1 | 12 of 12 | 12 of 12 | 0 of 6 |
| 2 | 12 of 12 | 12 of 12 | 0 of 6 |
| 3 | 12 of 12 | 12 of 12 | 0 of 6 |
| 4 | 11 of 12 | 12 of 12 | 0 of 6 |
| 5 | 12 of 12 | 12 of 12 | 0 of 6 |

## Planted risks no read caught

- None. Every planted risk was caught by at least one read.

## Findings on the real documents

Quotes below are checked by code against the room. These findings are not scored against a ground truth.

- No read returned a finding with a verified quote on a real document.

## How to read this

A planted risk counts as caught only if one finding carries exact quotes from both of its emails. Planted items are short fictional emails, easier to connect than a disguised real risk. A rerun gives different counts.
