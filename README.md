# Deal Proof

**Know how many planted risks a read caught.**

![A deal data room with two distant documents joined by one line](docs/hero-deal-proof.jpg)

[Landing page](https://deal-proof-production.up.railway.app/) | [35-second demo video](https://deal-proof-production.up.railway.app/demo.mp4)

Nobody can read the whole data room before the deadline. Whoever signs off still answers for what was in it.

Deal Proof is document intelligence for a data room: it looks for insight across the whole room, meaning risks that only appear when two distant documents are read together, and it scores every read against planted controls.

Paste the room into a chat and you get findings, with no way to know what was missed. Deal Proof plants known risks in the room first, so every read comes back with a score, and it merges repeated reads to close the gap.

**Who it is for.** Whoever signs the diligence report on a data room that nobody could read in full before the closing deadline, and answers for what was in it. Deal counsel, a diligence lead, a corp-dev head. This is a guess about who needs it. We have not interviewed anyone.

**Why it puts the whole room in one request.** Each planted risk lives in two places, far apart. Neither email states the risk on its own, and the risk only shows when both are read together. In the first room the two sit between 491,836 and 1,953,276 tokens apart. [SubQ Savant](https://subq.ai) takes the whole room in one request: 2,495,312 tokens for the first room and 2,038,265 for the second. We then ran short-context methods on the same rooms. This is what we measured, planted-risk recall (how many planted risks each read caught):

- First room: five whole-room reads caught 0, 7, 0, 8 and 8 of 12. Search first, in windows of 57,509 and 115,472 tokens, caught 0 of 12 in every run that answered.
- Second room (166 contracts): five whole-room reads caught 12, 12, 12, 11 and 12 of 12. Search first, in a window of 118,901 tokens, caught 0 of 12 in all 3 runs.
- We tried reading the first room in pieces of about 120K tokens and merging notes. That arm did not finish, so it has no result. See the table below.

Token counts in this README are API-reported prompt tokens: the room plus the instructions.

**What it automates.** You could plant controls by hand and paste the room into a chat. Deal Proof does that for you, with a score for every read (planted risks caught), a merged result over several reads, decoys that count the lone halves a read flags, and a code check of every quote. It shows how many planted controls a read recovered, nothing about real risks.

## What you can run today

Point Deal Proof at your data room, as a folder of `.txt`, `.md` and `.eml` files (subfolders are included). Each file is one item, in sorted path order (the two test rooms below are in date order). The room must be at least about 30,000 tokens, or the tool refuses it. The planted halves of a pair are kept at least the smaller of 15 percent of the room and 400,000 tokens apart. That is a minimum separation, not a cap, and the manifest records the actual distance of every pair. Use `--pairs`, `--decoys` and `--seed` to change the plan.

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

It lists the room size, the number of reads, planted risks caught per read and merged, decoys flagged, the planted risks no read caught (by kind), and the findings on the real documents with code-verified quotes and file names. It says in one line that the score measures planted controls and is not a count of real risks missed. An example for the contracts room, a test case and not a client, is in `results/contracts-20261213/memo-example.md`. The room file it reads is rebuilt by `calibrate build` (see Results files).

Tests and lint: `uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`.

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
- Token distance is not the same as retrieval difficulty. We did not test whether names or agreement references would let a retrieval step find both halves.
- The first room's raw responses are not shipped, to keep real people out of the repository. You cannot rescore those reads without rerunning them. You can check the scored files and the manifest. The second room's raw responses are shipped.
- The Enron emails are a public test case, not a client. The room is not a real transaction.
- The Python package is still called `segundo_lector` and the old command `sl` still works. Deal Proof is the new name for the same tool.
- Some commands in the CLI (`scope`, `analyze`, `eval`, `run`, `verify-gold`) come from an earlier version of this project. They are not part of Deal Proof and need files this repository does not ship.

## License

MIT. See `LICENSE`. The Enron emails and the FERC report keep their own status, described in `NOTICE`. This project is an independent entry and is not affiliated with Subquadratic.
