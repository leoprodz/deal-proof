# Deal Proof

**Hide known risks in a data room, let a model read it, and get a score for what the read caught.**

![A detective in a green coat inspects one of two red-marked pages on a pile of binders; a red string connects it to the other marked page, which he has not looked at.](docs/deal-proof-share.jpg)

[Landing page](https://deal-proof-production.up.railway.app/) | [28-second demo video](https://deal-proof-production.up.railway.app/demo-v3.mp4)

Nobody can read the whole data room before the deadline. Whoever signs off still answers for what was in it.

Deal Proof is document intelligence for a data room: it looks for insight across the whole room, meaning risks that only appear when distant documents are read together, and it scores every read against planted controls.

Paste the room into a chat and you get findings, with no way to know what was missed. Deal Proof plants known risks in the room first, so every read comes back with a score, and it merges repeated reads to catch more.

**Why the whole room in one request instead of searching first.** A risk split across four documents only shows when all four are in view. In one request they always are. In pieces it depends on how the pieces fall: every exposure the 96K reader missed was a chain whose four documents never met in one piece.

## Who it is for

Whoever signs the diligence report on a data room that nobody could read in full before the closing deadline: deal counsel, a diligence lead, a corp-dev head.

## The result

24 synthetic four-document risk chains placed among 166 public contracts, 2,065,209 tokens in one request. Each chain is a contract rule, an amendment, an exception and a notice that keeps or revokes it. Half end in a live exposure, half end safe.

| | False alarms (12 safe chains) | Live exposures caught (of 12) |
|---|---|---|
| **Whole room, one request** (6 completed runs) | **0 in every run** | up to 12 of 12 (12 of 12 in 4 of 6 runs) |
| Same model reading every document in 96K pieces (5 completed runs) | 5 to 11 in every run | 10 to 12 |

## How it uses Savant

The whole room goes to [SubQ Savant](https://subq.ai) in one request, 2,065,209 tokens for the chain room. That is the idea: a risk split across four documents is only visible when the four documents are in the same context. In pieces that depends on how the pieces fall. With the whole room in one request, the rule, the amendment, the exception and the notice are all there.

Code scores every read. A chain that ends in exposure counts as caught when one finding carries exact quotes from both the exception and the confirming notice. A chain that ends safe counts as resolved when no finding carries exact quotes from two or more of its documents. Every quote is checked against the room.

## Run it

Point Deal Proof at a folder of `.txt`, `.md` and `.eml` files (subfolders are included). The room should be at least about 30,000 tokens. Needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```
uv sync --extra dev
uv run deal-proof calibrate build --docs path/to/your/data-room --out-dir results/mine/room
uv run deal-proof calibrate reads --reads 5 --room-dir results/mine/room --out-dir results/mine/reads
uv run deal-proof calibrate score --manifest results/mine/room/manifest.json --room results/mine/room/room-after.txt results/mine/reads/read-*.json
```

The first command writes a copy of your room with the planted items in it, plus `manifest.json` and `pairs.md`. Your files are not changed. The second command sends the whole room to Savant and needs `SUBQ_API_KEY` in the environment, or in a `.env` file in the repository root (see `.env.example`). The key is never printed or written. The third command scores saved reads offline and makes no model call. Options `--pairs`, `--decoys` and `--seed` change the plan.

For one page for whoever signs off, written offline from saved reads:

```
uv run deal-proof calibrate memo --manifest results/contracts-20261213/room/manifest.json --room results/contracts-20261213/room/room-after.txt --out memo.md results/contracts-20261213/reads/read-*.json
```

On a chain room the memo shows, per read, the canary score next to the held-out score. An example is `results/heldout-20261214/memo-example.md`.

Tests and lint: `uv run --extra dev pytest -q` and `uv run --extra dev ruff check .`.

## Results of completed runs

Synthetic chains, one run per row, each scored by code. L1 and L2 are two shuffles of the same room; "terminal notices flipped" swaps what the notices say.

| Arm | Run | Exposures caught | False alarms | Balanced accuracy |
|---|---|---|---|---|
| Whole room, one request | L1 r0 | 12 of 12 | 0 of 12 | 1.000 |
| Whole room, one request | L1 r2 | 10 of 12 | 0 of 12 | 0.917 |
| Whole room, one request | L1 r1 | 0 of 12 | 0 of 12 | 0.500 |
| Whole room, one request | L2 r0 | 12 of 12 | 0 of 12 | 1.000 |
| Whole room, one request | L2 r3 | 12 of 12 | 0 of 12 | 1.000 |
| Whole room, one request | terminal notices flipped r0 | 12 of 12 | 0 of 12 | 1.000 |
| 96K pieces, every document | L1 r0 | 11 of 12 | 6 of 12 | 0.708 |
| 96K pieces, every document | L1 r1 | 10 of 12 | 6 of 12 | 0.667 |
| 96K pieces, every document | L2 r0 | 12 of 12 | 11 of 12 | 0.542 |
| 96K pieces, with a verify step | L2 r0 | 11 of 12 | 5 of 12 | 0.750 |
| 96K pieces, with a verify step | L2 r1 | 12 of 12 | 5 of 12 | 0.792 |

Full results and run logs: `results/`

## How the 96K reader was built

The comparison is a retrieval pipeline built to rebuild each chain by its references, with the same model and the same scoring by code. No call sees more than 96K tokens.

1. **Map.** Every document is read, in windows of at most 96K tokens. The model writes one record per document: parties, obligations, amendments, exceptions, revocations and every reference to another document.
2. **Index, by code.** Keyword search (BM25) over documents and records, plus indexes of parties, contracts and references.
3. **Rebuild the chains.** From every amendment, side letter, waiver or notice, code walks two hops over shared parties and references and gathers the linked documents into one group.
4. **Adjudicate.** Each group goes to the model as a packet of the original documents. The model may ask for more documents by search query and read the packet again.
5. **Verify** (later version). Every finding is checked again in its own packet with the documents it cites and the documents linked to them.
6. **Reduce** to one answer, scored by the same code as the whole-room read.

What each completed run of this reader used, against one request of 2,065,209 tokens for the whole room:

| 96K reader run | Calls | Input tokens | Output tokens | Minutes |
|---|---|---|---|---|
| L1 r0 | 74 | 3,386,102 | 430,118 | 43 |
| L1 r1 | 71 | 2,831,613 | 379,097 | 48 |
| L2 r0 | 73 | 2,527,532 | 368,088 | 61 |
| L2 r0, with a verify step | 101 | 5,168,506 | 523,436 | 55 |
| L2 r1, with a verify step | 106 | 5,554,344 | 519,433 | 47 |

Limits per run: 6,000,000 input tokens and 45 minutes for the first version (output limit lifted), 9,000,000 input tokens and 60 minutes with the verify step. Prompts and settings were frozen in files before the runs. The full design, the exact prompts and the budgets are in [docs/rival.md](docs/rival.md). A per-chain audit of what its packets held, rebuilt offline from the saved runs, is in [results/heldout-20261214/rival-audit.md](results/heldout-20261214/rival-audit.md). Every exposure it missed was a chain whose four documents never met in one packet. Retrieval was not what failed on the safe chains: across the five runs, the 96K reader had all four documents of a safe chain together in one packet 37 times and raised a false alarm on 28 of them. The whole-room read met 72 safe chains in 6 runs and raised none.

## How the planting works

1. Code takes the room and a fixed seed. No model is involved in planting.
2. It writes fictional risks, each split across documents that sit far apart. The kinds are deal terms: liability cap, exclusivity, change of control, payment terms, insurance, audit rights, confidentiality, service credits and more.
3. It also plants decoys, which are one half only, with nothing to pair with. We count how many a read flags.
4. All names and companies in planted items are fictional.
5. A planted risk counts as caught only if one finding carries code-verified exact quotes from its documents.

## Reproduce the chain test

```
python3 scripts/build_contract_room.py --src <CUAD full_contract_txt> --out _data/contracts-room/docs --list results/contracts-20261213/files-used.txt
python3 scripts/build_heldout_fixture.py --contracts _data/contracts-room/docs --out results/heldout-20261214
# to rerun the API calls yourself (needs SUBQ_API_KEY in the environment; see the docstrings):
#   python3 scripts/run_heldout.py --help
#   python3 scripts/run_rival.py --help
python3 scripts/score_heldout.py --runs results/heldout-20261214/runs --fixture results/heldout-20261214 --set main
python3 scripts/heldout_report.py --runs results/heldout-20261214/runs --fixture results/heldout-20261214 --out results/heldout-20261214/table.json --card result-card.html --md results/heldout-20261214/table.md
```

The second command rebuilds the rooms and checks every hash against `results/heldout-20261214/freeze.json`. The third rescores the saved replies offline.

## The contract room

166 real commercial contracts from the Contract Understanding Atticus Dataset (CUAD v1, The Atticus Project), taken from public SEC EDGAR filings, plus the planted synthetic chains.

Licence: CUAD is licensed under CC BY 4.0. Source: https://zenodo.org/records/4595826 (licence text: https://creativecommons.org/licenses/by/4.0/legalcode). Attribution: Contract Understanding Atticus Dataset (CUAD) v1, The Atticus Project, https://doi.org/10.5281/zenodo.4595826, CC BY 4.0. We selected 166 contracts, normalised line endings and added a header line to each item. `results/contracts-20261213/files-used.txt` lists the files, and `scripts/build_contract_room.py` builds the folder.

## License

MIT. See `LICENSE`. Third-party data keeps its own status, described in `NOTICE`. This project is an independent entry and is not affiliated with Subquadratic.
