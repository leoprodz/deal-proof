# Deal Proof

**A coverage test for reads of a data room: planted risks, planted exceptions, and what each method kept.**

![A detective in a green coat inspects one of two red-marked pages on a pile of binders; a red string connects it to the other marked page, which he has not looked at.](docs/deal-proof-share.jpg)

![A long row of plain document pages. Two pages far apart carry red wax-seal dots joined by a red thread, while a large check-mark stamp presses down from above.](docs/deal-proof-how.jpg)

[Landing page](https://deal-proof-production.up.railway.app/) | [28-second demo video](https://deal-proof-production.up.railway.app/demo-v3.mp4)

Nobody can read the whole data room before the deadline. Whoever signs off still answers for what was in it.

Deal Proof is document intelligence for a data room: it looks for insight across the whole room, meaning risks that only appear when two distant documents are read together, and it scores every read against planted controls.

Paste the room into a chat and you get findings, with no way to know what was missed. Deal Proof plants known risks in the room first, so every read comes back with a score, and it merges repeated reads to close the gap.

**Why the whole room in one request.** Read in 96K pieces, a model can meet the exception without the notice that revokes it. In our synthetic test, 4 of the piecewise reader's 6 false alarms came from packets missing part of the chain; the whole-room read raised none in any of its 6 completed runs. Details and limits below.

**Who it is for.** Whoever signs the diligence report on a data room that nobody could read in full before the closing deadline, and answers for what was in it. Deal counsel, a diligence lead, a corp-dev head. This is a guess about who needs it. We have not interviewed anyone.

**What we measured against a reader that also reads every document.** We built a short-context rival: windows of at most 96K tokens over the whole room, JSON records saved to disk, keyword search over the originals and the records, entity, contract and reference indexes, two hops of expansion, adjudication of the original documents in packets of up to 96K, and a final reducer that may not drop a documented finding. It uses the same model, [SubQ Savant](https://subq.ai). On 24 synthetic four-document chains added next to 166 public contracts, the same model, limited to 96K per call and reading every document in pieces, caught 11 of 12 live exposures and raised 6 false alarms on the 12 chains that end safe. Reading the whole room in one request caught 12 of 12 with 0 false alarms. One run per cell, and the runs are not independent samples. Six whole-room runs completed: four caught 12 of 12, one caught 10 of 12, and in one the model shortened every document id, so strict scoring gave that run 0 of 12. None of the six raised a false alarm. A second rival that verifies its findings and may correct or drop them (rival v2, prompts frozen before it ran) caught 11 of 12 with 5 false alarms in its one completed run; one of its replies hit the output cap twice, so it had records for 201 of 262 documents. The rival could finish only after we lifted the 128K output budget. The result is for this fixture only. Details, every run and the failures are in the section "24 chains, canary and held-out" below.

**What the older tests do and do not show.** Each planted email pair sits far apart: in the first room the two halves are between 491,836 and 1,953,276 tokens apart. Savant takes the whole room in one request: 2,495,312 tokens for the first room and 2,038,265 for the second. Planted-risk recall (how many planted risks each read caught):

- First room: five whole-room reads caught 0, 7, 0, 8 and 8 of 12. Search first, in windows of 57,509 and 115,472 tokens, caught 0 of 12 in every run that answered.
- Second room (166 contracts): five whole-room reads caught 12, 12, 12, 11 and 12 of 12. Search first, in a window of 118,901 tokens, caught 0 of 12 in all 3 runs.
- Marker control on the second room: the 30 planted emails are the only items whose sender ends in `.example`. We gathered them by that marker alone (about 2,981 prompt tokens) and read them together with the same prompt: 12 of 12 planted risks in both reads, 0 of 6 decoys. So the second-room result does not establish that a read needs long context. The planted emails give away where to look. A distance in tokens is a property of placement, not proof of need.
- We tried reading the first room in pieces of about 120K tokens and merging notes. That arm did not finish, so it has no result. See the table below.

Token counts in this README are API-reported prompt tokens: the room plus the instructions.

**What it automates.** You could plant controls by hand and paste the room into a chat. Deal Proof does that for you, with a score for every read (planted risks caught), a merged result over several reads, decoys that count the lone halves a read flags, and a code check of every quote. It shows how many planted controls a read recovered, nothing about real risks.

## What you can run today

Point Deal Proof at your data room, as a folder of `.txt`, `.md` and `.eml` files (subfolders are included). Each file is one item, in sorted path order (the first test room below is in date order, the second in sorted file-name order). The room must be at least about 30,000 tokens, or the tool refuses it. The planted halves of a pair are kept at least the smaller of 15 percent of the room and 400,000 tokens apart. That is a minimum separation, not a cap, and the manifest records the actual distance of every pair. Use `--pairs`, `--decoys` and `--seed` to change the plan.

Needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```
uv sync --extra dev
uv run deal-proof calibrate build --docs path/to/your/data-room --out-dir results/mine/room
uv run deal-proof calibrate reads --reads 5 --room-dir results/mine/room --out-dir results/mine/reads
uv run deal-proof calibrate score --manifest results/mine/room/manifest.json --room results/mine/room/room-after.txt results/mine/reads/read-*.json
```

The first command writes a copy of your room with the planted items in it, plus `manifest.json` and `pairs.md`. Your files are not changed. The second command needs a SubQ API key (put `SUBQ_API_KEY=...` in the environment, or in a `.env` file in the repository root, see `.env.example`). It sends the whole room, so check the price of the model first. The key is never printed or written. The third command scores saved reads offline and makes no model call.

Planted items are short fictional emails, so they do not match the style of your files. They test whether a read connects two distant items, not whether it could spot a disguised one.

## Diligence coverage memo

One page for whoever signs off, written offline from saved reads (no model call):

```
uv run deal-proof calibrate memo --manifest results/contracts-20261213/room/manifest.json --room results/contracts-20261213/room/room-after.txt --out memo.md results/contracts-20261213/reads/read-*.json
```

On a chain room (`results/heldout-20261214/main/manifest-layout1.json`) the memo instead shows, per read, the canary score next to the held-out score and flags a read that looks good on canaries but fails held-out chains; an example is `results/heldout-20261214/memo-example.md`. On a planted-pairs room it lists the room size, the number of reads, planted risks caught per read and merged, decoys flagged, the planted risks no read caught (by kind), and the findings on the real documents with code-verified quotes and file names. It says in one line that the score measures planted controls and is not a count of real risks missed. An example for the contracts room, a test case and not a client, is in `results/contracts-20261213/memo-example.md`. The room file it reads is rebuilt by `calibrate build` (see Results files).

Tests and lint: `uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`.

## 24 chains, canary and held-out

The fixture is 24 synthetic four-document chains added as separate documents next to the 166 public contracts (2,065,209 prompt tokens in all). Each chain is a contract rule, an amendment, a side letter that grants an exception, and a notice that either confirms the exception (the chain ends in a live exposure) or revokes it (the rule applies again, so the chain ends safe). Twelve chains end in an exposure and twelve end safe. Twelve are canaries and twelve are held out, six of each kind in each group. The model gets no labels. The documents use the file-name styles, vocabulary and contract formats of the room and carry no marker, but they are shorter than most of the contracts, so length could still mark them. Everything is deterministic from seed 20261214. A small separate development set of 4 chains was used to debug both arms.

Frozen before any scored run: the 24-chain manifest, the prompts, the budgets and the pass thresholds, with hashes, in `results/heldout-20261214/freeze.json`. The rival's own prompts and settings were frozen after the first whole-room and oracle runs were launched and before any rival run on the main room was scored.

How a read is scored, by code. A chain that ends in exposure is resolved when one finding carries exact quotes from both the exception and the confirming notice (two documents are enough, four are not required). A chain that ends safe is resolved when no finding carries exact quotes from two or more of its documents; that measures the absence of a false alarm, not understanding. Operational failures (timeouts, empty or truncated replies) are reported apart from wrong answers.

On 24 synthetic four-document chains added next to 166 public contracts, the same model, limited to 96K per call and reading every document in pieces, caught 11 of 12 live exposures and raised 6 false alarms on the 12 chains that end safe. Reading the whole room in one request caught 12 of 12 with 0 false alarms. One run per cell, and the runs are not independent samples. Six whole-room runs completed: four caught 12 of 12, one caught 10 of 12, and in one the model shortened every document id, so strict scoring gave that run 0 of 12. None of the six raised a false alarm. A second rival that verifies its findings and may correct or drop them (rival v2, prompts frozen before it ran) caught 11 of 12 with 5 false alarms in its one completed run; one of its replies hit the output cap twice, so it had records for 201 of 262 documents. The rival could finish only after we lifted the 128K output budget. The result is for this fixture only.

| Arm | Run | Exposures caught | False alarms on safe chains | Balanced accuracy | Canary | Held-out |
|---|---|---|---|---|---|---|
| Whole room, one request | layout 1 r0 | 12 of 12 | 0 of 12 | 1.000 | 1.000 | 1.000 |
| Whole room, one request | layout 1 r1 | 0 of 12 | 0 of 12 | 0.500 | 0.500 | 0.500 |
| Whole room, one request | layout 2 r0 | 12 of 12 | 0 of 12 | 1.000 | 1.000 | 1.000 |
| Whole room, one request | layout 2 r1 | operational failure: error: The read operation timed out | | | | |
| Whole room, one request | layout 2 r2 | operational failure: error: The read operation timed out | | | | |
| Rival, 96K windows, 128K output budget | layout 1 r0 | operational failure: incomplete: 122 of 262 documents read, 24 calls skipped (budget) | | | | |
| Rival, 96K windows, 128K output budget | layout 1 r1 | not run (time or free tier) | | | | |
| Rival, 96K windows, 128K output budget | layout 2 r0 | not run (time or free tier) | | | | |
| Rival, 96K windows, 128K output budget | layout 2 r1 | not run (time or free tier) | | | | |
| Oracle (relevant documents only) | layout 1 r0 | 12 of 12 | 0 of 12 | 1.000 | 1.000 | 1.000 |
| Whole room, one request | terminal notices flipped r0 | 12 of 12 | 0 of 12 | 1.000 | 1.000 | 1.000 |
| Rival, 96K windows, 128K output budget | terminal notices flipped r0 | not run (time or free tier) | | | | |
| Oracle (relevant documents only) | terminal notices flipped r0 | operational failure: error: The read operation timed out | | | | |
| Rival, 96K windows, output cap lifted | layout 1 r0 | 11 of 12 | 6 of 12 | 0.708 | 0.833 | 0.583 |
| Rival, 96K windows, output cap lifted | layout 1 r1 | 10 of 12 | 6 of 12 | 0.667 | 0.750 | 0.583 |
| Rival, 96K windows, output cap lifted | layout 2 r0 | 12 of 12 | 11 of 12 | 0.542 | 0.500 | 0.583 |
| Rival, 96K windows, output cap lifted | layout 2 r1 | not run (time or free tier) | | | | |
| Rival, 96K windows, output cap lifted | terminal notices flipped r0 | not run (time or free tier) | | | | |
| Whole room, one request | layout 1 r2 | 10 of 12 | 0 of 12 | 0.917 | 0.917 | 0.917 |
| Whole room, one request | layout 2 r3 | 12 of 12 | 0 of 12 | 1.000 | 1.000 | 1.000 |
| Rival v2, 96K windows, verifies and may drop findings | layout 2 r0 | 11 of 12 | 5 of 12 | 0.750 | | |
| Rival v2, 96K windows, verifies and may drop findings | layout 1 r0 | operational failure: one map window never answered within the client timeout; abandoned | | | | |
| Rival v2b (v2 plus retry of cut replies) | layout 1 r0, layout 2 r0 | no final answer: the session running them was interrupted | | | | |

| Arm | Run | Input tokens | Output tokens | Calls | Seconds |
|---|---|---|---|---|---|
| Whole room, one request | layout 1 r0 | 2,065,209 | 17,743 | 1 | 186.29 |
| Whole room, one request | layout 1 r1 | 2,065,209 | 16,162 | 1 | 207.51 |
| Whole room, one request | layout 2 r0 | 2,065,209 | 23,603 | 1 | 285.17 |
| Rival, 96K windows, 128K output budget | layout 1 r0 | 1,407,742 | 146,986 | 45 | 659.9 |
| Oracle (relevant documents only) | layout 1 r0 | 29,925 | 15,188 | 1 | 72.11 |
| Whole room, one request | terminal notices flipped r0 | 2,065,214 | 14,499 | 1 | 141.41 |
| Rival, 96K windows, output cap lifted | layout 1 r0 | 3,386,102 | 430,118 | 74 | 2592.2 |
| Rival, 96K windows, output cap lifted | layout 1 r1 | 2,831,613 | 379,097 | 71 | 2876.6 |
| Rival, 96K windows, output cap lifted | layout 2 r0 | 2,527,532 | 368,088 | 73 | 3646.3 |

Pre-fixed thresholds ("whole" is the whole-room arm; "rival" is the rival with its output cap lifted, the only version that finished):

- whole vs rival, layout1 r0: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: **pass**
- whole vs rival, layout1 r1: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: **fail**
- whole vs rival, layout2 r0: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: **pass**
- whole vs rival, layout2 r1: whole balanced accuracy >= 85%, lead >= 20 points, <= 1 false alarm: **not run**
- oracle resolves >= 23 of 24 chains: **pass**
- counterfactual: whole resolves both states for >= 20 chains and leads rival by >= 15 points: **not run**

What happened, in order:

- The rival under the frozen budget (128K output tokens per workflow) did not finish. Every map call spent between 3,385 and 11,161 output tokens, reasoning included, so the budget ran out after about two thirds of the windows and records existed for 122 of 262 documents. That is "comparison inconclusive under the frozen budget". We then reran it with the output cap lifted (400K for the first run, 700K for the others), a declared deviation, so the comparison could be read. Even then each run lost one call: the first run also lost 3 calls to the 400K cap, and the two later runs lost 10 and 15 calls to the 45-minute workflow limit. In layout 2 the rival caught 12 of 12 exposures and raised 11 false alarms on the 12 safe chains.
- The whole-room arm: its first answer in layout 1 came back empty because all 16,384 reply tokens went to reasoning. Following the rule fixed in advance (first attempt 16,384 tokens, retries 32,000), the retry answered. One whole-room run cited shortened document ids, so none of its quotes could be matched and strict scoring gave 0 of 12; with abbreviated ids mapped back by prefix, a diagnostic only, it would score 12 of 12. Two layout-2 whole-room workflows (repeat 1 and its replacement repeat 2) produced no usable answer: their attempts timed out or were cut off at the reply cap. The oracle on the flipped notices timed out in all 4 attempts. Those are operational failures, listed above. The second repeat of the rival on layout 2 and the rival on the flipped notices were not run (time).
- In the first rival run, 4 of its 6 false alarms came from chains whose candidate group did not hold all four documents, but 2 had all four documents in the packet and it still reported the exception as live. The final reducer was not allowed to drop a documented finding, which keeps every false alarm.

Reproduce (the first three steps need no API key):

```
python3 scripts/build_contract_room.py --src <CUAD full_contract_txt> --out _data/contracts-room/docs --list results/contracts-20261213/files-used.txt
python3 scripts/build_heldout_fixture.py --contracts _data/contracts-room/docs --out results/heldout-20261214
# to rerun the API calls yourself (needs SUBQ_API_KEY in the environment; see the docstrings):
#   python3 scripts/run_heldout.py --help
#   python3 scripts/run_rival.py --help
python3 scripts/score_heldout.py --runs results/heldout-20261214/runs --fixture results/heldout-20261214 --set main
python3 scripts/heldout_report.py --runs results/heldout-20261214/runs --fixture results/heldout-20261214 --out results/heldout-20261214/table.json --card result-card.html --md results/heldout-20261214/table.md
```

The second command rebuilds the rooms and checks every hash against `freeze.json`; a clean copy of this repository gave an identical `freeze.json`. The third rescored the saved replies. Re-running the model is a separate step and will not give identical replies. The runner scripts that called the API are not in this repository.

Marker control: `results/heldout-20261214/marker/` holds the two replies of the control that read only the planted emails of the second room.

Per read, canary score next to held-out score, offline (`calibrate memo` on a chain manifest): `results/heldout-20261214/memo-example.md`.

## First room: five reads

The room is 2,495,312 prompt tokens: 6,117 real emails from a public dataset, one regulator report and 30 planted emails. The same prompt was sent five times. Every read was one request.

| Read | Prompt tokens | Seconds | Planted risks caught | Merged so far | Decoys flagged |
|---|---|---|---|---|---|
| 1 | 2,495,312 | 156 | 0 of 12 | 0 of 12 | 0 of 6 |
| 2 | 2,495,312 | 157 | 7 of 12 | 7 of 12 | 0 of 6 |
| 3 | 2,495,312 | 91 | 0 of 12 | 7 of 12 | 0 of 6 |
| 4 | 2,495,312 | 100 | 8 of 12 | 11 of 12 | 0 of 6 |
| 5 | 2,495,312 | 155 | 8 of 12 | 11 of 12 | 0 of 6 |

Two of the five reads caught none of the planted risks. They still returned findings (6 and 3) about real items in the room. One planted risk was never caught in five reads. Merged: 11 of 12.

## Second room: 166 public contracts

A second test room made of 166 real commercial contracts from the Contract Understanding Atticus Dataset (CUAD v1, The Atticus Project), taken from public SEC EDGAR filings, plus 30 planted fictional emails. Same prompt, scorer and seed as the first room. Five whole-room reads, each one request of 2,038,265 prompt tokens.

| Read | Planted risks caught | Merged so far | Decoys flagged |
|---|---|---|---|
| 1 | 12 of 12 | 12 of 12 | 0 of 6 |
| 2 | 12 of 12 | 12 of 12 | 0 of 6 |
| 3 | 12 of 12 | 12 of 12 | 0 of 6 |
| 4 | 11 of 12 | 12 of 12 | 0 of 6 |
| 5 | 12 of 12 | 12 of 12 | 0 of 6 |

Read 4 missed the change-of-control pair, which the other four caught. Every finding in every read was about a planted pair. No read returned a finding about a real contract.

Search first (keyword search, a window of 118,901 prompt tokens, same prompt), three runs: 0 of 12 in each, with 0 of 6 decoys flagged. Two runs returned no findings and one returned one finding about a real contract.

**Caveat.** The planted emails are the only emails among the contracts, so they stand out by format. This is an easier test than the first room. The numbers say nothing about finding risks that are not marked by their format. The planted risks are fictional, and we did not score real findings.

The raw responses are shipped in `results/contracts-20261213/runs/` and `results/contracts-20261213/reads/`. They quote only public contracts and our fictional emails. `table.json` and `reads-merged.json` in the same folder have the scores. You can rescore them offline with the `calibrate score` command above and `results/contracts-20261213/room/manifest.json`.

## Whole room in one request vs short-context methods

Same prompt, same scorer, same seed. "Caught" is planted-risk recall: planted risks caught out of 12. Prompt tokens are API-reported.

| Room | Method | Prompt tokens | Runs that answered | Planted risks caught, per run | Decoys flagged |
|---|---|---|---|---|---|
| First (emails and a report) | Whole room, one request | 2,495,312 | 5 | 0, 7, 0, 8, 8 of 12 (merged 11 of 12) | 0 of 6 |
| First | Plain keyword search (BM25), 64K window | 57,509 | 2 of 3 | 0, 0 of 12 | 0 of 6 |
| First | Plain keyword search (BM25), 128K window | 115,472 | 3 of 3 | 0, 0, 0 of 12 | 0 of 6 |
| First | Keyword search with hand-written legal risk words, 128K window | 117,883 | 2 of 3 | 0, 0 of 12 | 0 of 6 |
| First | Entity-aware iterative search, 3 rounds plus a final answer, 128K window per call | 114,989 and 114,257 (largest single call) | both final answers returned; round 2 timed out in run 1, rounds 2 and 3 in run 2 | 0, 0 of 12 | 0 of 6 |
| Second (166 contracts) | Whole room, one request | 2,038,265 | 5 | 12, 12, 12, 11, 12 of 12 (merged 12 of 12) | 0 of 6 |
| Second | Search first (BM25) | 118,901 | 3 of 3 | 0, 0, 0 of 12 | 0 of 6 |

The "64K" and "128K" labels are the windows we aimed for. Our character-per-token estimate was too high, so the windows held the real token counts shown.

Keyword search is one short-context method. The table now includes one entity-aware iterative retrieval baseline on the first room only (see below). It does not cover the second room, other iterative designs, or a stronger entity index. Nor does it compare cost or total compute: the whole-room reads sent far more tokens per request (see the prompt-token column).

Entity-aware iterative search (first room, same model and prompt): round 1 is the keyword window for the review task. The model answers the task, lists the entities it read (companies, counterparties, contracts, amounts) and proposes follow-up queries. Rounds 2 and 3 retrieve new chunks for those queries and entities, and a final call answers with the notes from earlier rounds. Each call stayed under 128K prompt tokens. Two runs, final answers scored by the same scorer: 0 of 12 planted risks, 0 of 6 decoys, in both. Operational failures: round 2 timed out in both runs and round 3 in run 2 (client timeout, retried once), so run 1 completed three calls and run 2 two. None of the 24 planted halves was ever in a window we built, so the model never saw a planted email; entities it listed came from real emails and did not lead to the fictional planted names. That is a limit of this design on this test and not a proof that no entity-aware method can find them. Totals per run are in `results/entity-20261213/table.json` (the raw responses quote real emails and are not shipped).

Unfinished arms, with counts. They have no result and are not zeros:

- Reading the first room in pieces of about 120K tokens, then merging notes (facts-120k). First run (high reasoning effort): 21 windows, 3 returned notes, 8 returned empty text because the model spent its whole 16,000-token output cap on reasoning, 10 timed out. The notes held 2 of the 24 planted halves and no pair with both halves, and the merge step caught 0 of 12. That 0 mostly shows the arm failing to run. Second run (low effort, 3 requests at a time): stopped at our time limit with 10 of 21 windows recorded, 4 with notes, 3 with empty text, 3 timed out, the rest not finished. No merge step ran. There is no result for this arm.
- An earlier read-in-pieces attempt: 7 of 21 windows returned, no merge step ran.
- Keyword search runs without an answer: one 64K run (error), one hand-written-risk-words run (rate limit, 7 attempts).

## How the planting works

1. Code takes the room (emails and documents; the first room in date order, a folder you point it at in sorted path order) and a fixed seed, 20261213. No model is involved in planting.
2. It writes 12 risks, each split across two emails. The kinds are deal terms: liability cap vs a much larger exposure, exclusivity vs a second supplier, change-of-control termination right vs a counterparty that is most of the revenue, a guarantee that expires before the obligation it backs, a payment to a vendor an officer owns, a permit that expires inside the required operating period, insurance lapsed before the incident date, a price floor vs a sale below it, a financial covenant vs a forecast that breaks it, assignment consent vs work moved to a subcontractor, a license that ends before the period the business relies on it, and a most-favoured pricing promise vs a lower quote to another customer. Neither half states the risk on its own: for example one email says liability is limited to $2,000,000, and another, 790,332 tokens away, says a single outage could cost about $20,000,000.
3. It also plants 6 decoys, which are one half only, with nothing to pair with. We count how many a read flags.
4. The halves of a pair are placed at least 400,000 tokens apart (for your own folder, at least the smaller of 400,000 tokens and 15 percent of the room). That is a minimum separation, not a cap.
5. All names and companies in planted emails are fictional, and their addresses end in `.example`.
6. A planted risk counts as caught only if one finding carries code-verified exact quotes from both of its emails. Code checks every quote against the room, exactly.

`results/calibrate-20261213/pairs.md` lists every pair of the first room, with positions and the full text of the planted emails.

## Reproduce the first room

### 1. Get the test room

The test room is the public Enron email dataset (Carnegie Mellon, CALO project) plus one public regulator report. Neither is in this repository.

```
python3 scripts/fetch_corpus.py --dest _data/enron
uv run deal-proof ingest --maildir _data/enron/corpus/maildir --out _data/enron/emails.jsonl
```

`fetch_corpus.py` downloads the roughly 423 MB archive from `https://www.cs.cmu.edu/~enron/` and pins its sha256.

The report is the FERC Final Report on Price Manipulation in Western Markets, Docket PA02-2-000, Part II, March 2003. It is a US federal government work. Save its plain text as `_data/ferc/part-i-ii.txt` (for example with `pdftotext` on the PDF from the FERC website), then:

```
python3 scripts/build_case_docs.py --ferc-dir _data/ferc --out results/case-docs.json
```

Create only `part-i-ii.txt`. If a `part-i.txt` is also present the script adds a second document and the room changes.

Not tested by us from scratch: the download, the `ingest` step on a fresh download, and the report text extraction. The room we scored was built from an `emails.jsonl` and a `case-docs.json` made earlier on our machine. Given those two files, `calibrate build` reproduced `room_sha256_after` and `room_sha256_before` from the manifest exactly. If your extraction of the report differs by a single character, your hashes will differ and you have a slightly different room.

### 2. Build the room and plant the risks

```
uv run deal-proof calibrate build --out-dir results/calibrate/room
```

This writes `room-before.txt`, `room-after.txt`, `manifest.json` and `seeded-emails.json`. Compare the sha256 of your `room-after.txt` with `room_sha256_after` in `results/calibrate-20261213/manifest.json`. The two room files are large and are not in this repository.

### 3. Read the room and score it

```
uv run deal-proof calibrate reads --reads 5 --room-dir results/calibrate/room --out-dir results/calibrate/reads
```

This runs five whole-room reads, saves each response, and prints the score of each read and the merged score for 1 to 5 reads. Score saved reads offline:

```
uv run deal-proof calibrate score --manifest results/calibrate/room/manifest.json --room results/calibrate/room/room-after.txt results/calibrate/reads/read-*.json
uv run deal-proof calibrate reads --manifest results/calibrate/room/manifest.json --room results/calibrate/room/room-after.txt results/calibrate/reads/read-*.json
```

The raw responses for the first room quote real emails from the dataset, so they are not shipped. What is shipped is the scored result, see below.

## Second room: source and licence

The API reported 2,038,265 prompt tokens for the contracts room, fewer than our chars/4 estimate.

Licence: CUAD is licensed under CC BY 4.0. The dataset's own README says: "CUAD is licensed under the Creative Commons Attribution 4.0 (CC BY 4.0) license and free to the public for commercial and non-commercial use." It also says: "We make no representations or warranties regarding the license status of the underlying contracts, which are publicly available and downloadable from EDGAR." Source: https://zenodo.org/records/4595826 (licence text: https://creativecommons.org/licenses/by/4.0/legalcode).

Attribution: Contract Understanding Atticus Dataset (CUAD) v1, The Atticus Project, https://doi.org/10.5281/zenodo.4595826, CC BY 4.0. We selected 166 contracts, normalised line endings and added a header line to each item. The planted emails are ours. `results/contracts-20261213/files-used.txt` lists the files, and `scripts/build_contract_room.py` builds the folder.

## Results files

In `results/calibrate-20261213/`:

- `manifest.json`: the seed, where every planted email sits, the room hashes and the room counts.
- `seeded-emails.json`: the 30 planted emails (fictional).
- `pairs.md`: the 12 pairs and 6 decoys in readable form.
- `table.json`: one row per arm and repeat, with caught keys, half-caught keys, decoy false alarms, quote checks and distance bins.
- `reads-merged.json`: the five full-room reads scored one by one and merged, in the order they ran.
- `runs-scored/`: one file per run with only the score and the text of findings about planted risks. No text from real emails.

In `results/entity-20261213/`: `table.json`, the scored entity-aware runs (counts only, no email text).

In `results/contracts-20261213/`: `memo-example.md`, `table.json`, `reads-merged.json`, `files-used.txt`, `runs/` and `reads/` (raw responses), and `room/manifest.json` and `room/pairs.md`.

`room-before.txt` and `room-after.txt` are rebuilt by `calibrate build`. Their sha256 values are in `manifest.json`.

## Limits

- We have not tested this with a deal team. The person described above is a hypothesis.
- The score is planted-risk recall. It does not measure how many real risks a review misses, and we have not shown that one predicts the other.
- The planted emails are written by us and name fictional companies, so they are not camouflaged the way a real risk is. Catching one shows the read connected two distant items. It does not show the read finds every real risk.
- A finding must quote both planted emails to count, so a correct finding worded differently would not be scored.
- The real findings in the room were not scored against a ground truth.
- Two rooms, five whole-room reads each. The model is sampled, so a rerun gives different counts. The search arms ran two or three times each, so their counts are indicative only.
- Token distance is not the same as retrieval difficulty. The 24-chain test shares party names across the documents of a chain, which lets a short-context system link them; that is the alternative the whole-room read has to beat, and it did so here only in some runs.
- The 24 chains are synthetic, written by us in the style of the room. They are shorter than most of the contracts. Runs of the same content in two layouts are not independent samples, and each cell is one run. A whole-room run lost every citation to shortened document ids, and several runs timed out. We have not validated any of this with lawyers, clients or real risks, and the result says nothing about real data rooms.
- The first room's raw responses are not shipped, to keep real people out of the repository. You cannot rescore those reads without rerunning them. You can check the scored files and the manifest. The second room's raw responses are shipped.
- The Enron emails are a public test case, not a client. The room is not a real transaction.
- The Python package is still called `segundo_lector` and the old command `sl` still works. Deal Proof is the new name for the same tool.
- Some commands in the CLI (`scope`, `analyze`, `eval`, `run`, `verify-gold`) come from an earlier version of this project. They are not part of Deal Proof and need files this repository does not ship.

## License

MIT. See `LICENSE`. The Enron emails and the FERC report keep their own status, described in `NOTICE`. This project is an independent entry and is not affiliated with Subquadratic.
