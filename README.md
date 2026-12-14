# Deal Proof

**What did the review miss?**

Nobody can read the whole data room before the deadline. Whoever signs off still answers for what was in it.

Paste the room into a chat and you get findings, with no way to know what was missed. Deal Proof plants known risks in the room first, so every read comes back with a score, and it merges repeated reads to close the gap.

**Who it is for.** Whoever has to sign off on a data room that nobody could read in full. Deal counsel, a diligence lead, a corp-dev head. This is a guess about who needs it. We have not interviewed anyone.

**Why it needs the whole room in one request.** Each planted risk lives in two places, far apart. It only exists when both emails are read together, and the two sit between 491,836 and 1,953,276 tokens apart. A search step has to decide what to fetch before anything has been read. A reader that takes the room in pieces never has both halves on the table. [SubQ Savant](https://subq.ai) takes the whole room, 2,495,312 tokens, in one request. On the same room, search first with a 64K window caught 0 of 12, in each of the two runs that returned an answer. With a 128K window it also caught 0 of 12, in each of three runs. In practice the two windows held 57,509 and 115,472 tokens.

**What a chat window would not give you.** A score for every read (planted risks caught), a merged result over several reads, decoys to catch a reader that flags anything unusual, and a code check of every quote.

## The result: five reads of one room

The room is 2,495,312 tokens: 6,117 real emails from a public dataset, one regulator report and 30 planted emails. The same prompt was sent five times. Every read was one request.

| Read | Prompt tokens | Seconds | Planted risks caught | Merged so far | Decoys flagged |
|---|---|---|---|---|---|
| 1 | 2,495,312 | 156 | 0 of 12 | 0 of 12 | 0 of 6 |
| 2 | 2,495,312 | 157 | 7 of 12 | 7 of 12 | 0 of 6 |
| 3 | 2,495,312 | 91 | 0 of 12 | 7 of 12 | 0 of 6 |
| 4 | 2,495,312 | 100 | 8 of 12 | 11 of 12 | 0 of 6 |
| 5 | 2,495,312 | 155 | 8 of 12 | 11 of 12 | 0 of 6 |

Two of the five reads caught none of the planted risks. They still returned findings (6 and 3) about real items in the room. One planted risk was never caught in five reads.

The search arms, same room, same prompt, same scoring:

| Arm | Runs with an answer | Prompt tokens | Planted risks caught | Decoys flagged |
|---|---|---|---|---|
| Search first, 64K window (BM25) | 2 of 3 | 57,509 | 0 of 12 in each run | 0 of 6 |
| Search first, 128K window (BM25) | 3 of 3 | 115,472 | 0 of 12 in each run | 0 of 6 |

The search arms did return findings, 5 to 7 per run, about real items in the room. None cited a planted email.

All numbers come from the files in `results/calibrate-20261213/`. The model is sampled, so a rerun gives different counts.

## How the planting works

1. Code takes the room (emails and documents, in date order) and a fixed seed, 20261213. No model is involved in planting.
2. It writes 12 risks, each split across two emails. Each half is harmless alone: for example one email says liability is limited to $2,000,000, and another, 790,332 tokens away, says a single outage could cost about $20,000,000.
3. It also plants 6 decoys, which are one half only, with nothing to pair with. A reader that flags a decoy flags anything unusual.
4. The halves of a pair are placed at least 400,000 tokens apart.
5. All names and companies in planted emails are fictional, and their addresses end in `.example`.
6. A planted risk counts as caught only if one finding carries code-verified exact quotes from both of its emails. Code checks every quote against the room, exactly.

`results/calibrate-20261213/pairs.md` lists every pair, with positions and the full text of the planted emails.

## How to run

Needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```
uv sync --extra dev
uv run deal-proof --help
uv run --extra dev pytest -q
```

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

You need a SubQ API key. Put `SUBQ_API_KEY=...` in the environment, or in a file named `.env` in the repository root (see `.env.example`). The key is never printed or written. Check the current price of the model before you run: one read sends about 2.5 million tokens.

```
uv run deal-proof calibrate reads --reads 5 --room-dir results/calibrate/room --out-dir results/calibrate/reads
```

This runs five whole-room reads, saves each response, and prints the score of each read and the merged score for 1 to 5 reads.

### 4. Score saved reads offline

Scoring makes no model call:

```
uv run deal-proof calibrate score --manifest results/calibrate/room/manifest.json --room results/calibrate/room/room-after.txt results/calibrate/reads/read-*.json
uv run deal-proof calibrate reads --manifest results/calibrate/room/manifest.json --room results/calibrate/room/room-after.txt results/calibrate/reads/read-*.json
```

The raw responses we scored quote real emails from the dataset, so they are not shipped here. What is shipped is the scored result, see below.

## Use it on your own folder

Point Deal Proof at any folder of `.txt`, `.md` and `.eml` files (subfolders are included). Each file is one item, in sorted path order. The room must be at least about 30,000 tokens, or the tool refuses it. The planted halves are kept at least 15 percent of the room apart (at most 400,000 tokens), and the manifest records the distance of every pair. Use `--pairs`, `--decoys` and `--seed` to change the plan.

```
uv run deal-proof calibrate build --docs path/to/your/folder --out-dir results/mine/room
uv run deal-proof calibrate reads --reads 5 --room-dir results/mine/room --out-dir results/mine/reads
uv run deal-proof calibrate score --manifest results/mine/room/manifest.json --room results/mine/room/room-after.txt results/mine/reads/read-*.json
```

The first command writes a copy of your room with the planted items in it, plus `manifest.json` and `pairs.md`. Your files are not changed. The second step needs the SubQ API key and sends the whole room, so check the price first. Planted items are short fictional emails, so they do not match the style of your files. They test whether a read connects two distant items, not whether it could spot a disguised one.

## Second room: public contracts

A second test room made of 166 real commercial contracts from the Contract Understanding Atticus Dataset (CUAD v1, The Atticus Project): contracts taken from public SEC EDGAR filings. It is about 2.4 million tokens by our estimate, plus 30 planted fictional emails.

Licence: CUAD is licensed under CC BY 4.0. The dataset's own README says: "CUAD is licensed under the Creative Commons Attribution 4.0 (CC BY 4.0) license and free to the public for commercial and non-commercial use." It also says: "We make no representations or warranties regarding the license status of the underlying contracts, which are publicly available and downloadable from EDGAR." Source: https://zenodo.org/records/4595826 (licence text: https://creativecommons.org/licenses/by/4.0/legalcode).

Attribution: Contract Understanding Atticus Dataset (CUAD) v1, The Atticus Project, https://doi.org/10.5281/zenodo.4595826, CC BY 4.0. We selected 166 contracts, normalised line endings and added a header line to each item. The planted emails are ours.

Results are pending: the model reads of this room have not been run yet. `results/contracts-20261213/` has the manifest, `pairs.md` and the list of files used. `scripts/build_contract_room.py` rebuilds the same selection from the Zenodo download.

## Results files

In `results/calibrate-20261213/`:

- `manifest.json`: the seed, where every planted email sits, the room hashes and the room counts.
- `seeded-emails.json`: the 30 planted emails (fictional).
- `pairs.md`: the 12 pairs and 6 decoys in readable form.
- `table.json`: one row per arm and repeat, with caught keys, half-caught keys, decoy false alarms, quote checks and distance bins.
- `reads-merged.json`: the five full-room reads scored one by one and merged, in the order they ran.
- `runs-scored/`: one file per run with only the score and the text of findings about planted risks. No text from real emails.

`room-before.txt` and `room-after.txt` are rebuilt by `calibrate build`. Their sha256 values are in `manifest.json`.

## Limits

- We have not tested this with a deal team. The person described above is a hypothesis.
- The planted emails are written by us and name fictional companies, so they are not camouflaged the way a real risk is. Catching one shows the read connected two distant items. It does not show the read finds every real risk.
- The real findings in the room were not scored against a ground truth.
- One room, five reads. The model is sampled, so a rerun gives different counts.
- One planted risk was never caught in five reads.
- The Enron emails are a public test case, not a client. The room is not a real transaction.
- The search arms ran two or three times each, not five, so their counts are indicative only. One 64K run returned an error and has no score.
- Two more arms were planned and did not finish, so we report no result for them: a search with a list of risk words written to help it, and a read of the room in pieces of about 120K tokens, merged afterwards. The first never got an answer. The second completed only part of its windows. Do not read the 0 of 12 above as a result for the best possible search. It is a result for a plain search on the task text.
- The windows were meant to be 64K and 128K tokens. Our estimate of characters per token was too high, so they held 57,509 and 115,472 tokens.
- The token counts are the ones the API reported for the prompt.
- To keep real people out of the repository, the raw model responses are not shipped. You cannot rescore our reads without rerunning them. You can check the scored files and the manifest.
- The Python package is still called `segundo_lector` and the old command `sl` still works. Deal Proof is the new name for the same tool.
- Some commands in the CLI (`scope`, `analyze`, `eval`, `run`, `verify-gold`) come from an earlier version of this project. They are not part of Deal Proof and need files this repository does not ship.

## License

MIT. See `LICENSE`. The Enron emails and the FERC report keep their own status, described in `NOTICE`. This project is an independent entry and is not affiliated with Subquadratic.
