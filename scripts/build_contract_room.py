"""Pick a deterministic subset of CUAD v1 plain-text contracts and copy it to a docs folder.

CUAD v1 (The Atticus Project, CC BY 4.0): https://zenodo.org/records/4595826

Rule: sort by file name; skip files under 2,000 characters and exact duplicates (same text);
add files until the room reaches the target token estimate (the repo's own `token_estimate`).
No model. Run, then build the room with `deal-proof calibrate build --docs`.

    python3 scripts/build_contract_room.py --src _data/cuad/x/CUAD_v1/full_contract_txt \
        --out _data/contracts-room/docs
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from segundo_lector.tokens import token_estimate

MIN_CHARS = 2_000
TARGET_TOKENS = 2_400_000


def pick(src: Path, target: int = TARGET_TOKENS) -> tuple[list[tuple[Path, int]], dict]:
    chosen: list[tuple[Path, int]] = []
    seen: set[str] = set()
    stats = {"too_short": 0, "duplicates": 0}
    total = 0
    for path in sorted(src.glob("*.txt"), key=lambda p: p.name):
        if total >= target:
            break
        text = path.read_text(encoding="utf-8", errors="replace")
        if len(text) < MIN_CHARS:
            stats["too_short"] += 1
            continue
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest in seen:
            stats["duplicates"] += 1
            continue
        seen.add(digest)
        tokens = token_estimate(text)
        chosen.append((path, tokens))
        total += tokens
    stats["estimated_tokens"] = total
    return chosen, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", required=True, help="folder with the CUAD full_contract_txt files")
    parser.add_argument("--out", required=True, help="folder to copy the chosen contracts into")
    parser.add_argument("--target-tokens", type=int, default=TARGET_TOKENS)
    parser.add_argument("--list", help="write the chosen file names here, one per line")
    args = parser.parse_args()
    chosen, stats = pick(Path(args.src), args.target_tokens)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for path, _ in chosen:
        shutil.copyfile(path, out / path.name)
    if args.list:
        Path(args.list).parent.mkdir(parents=True, exist_ok=True)
        Path(args.list).write_text("".join(f"{p.name}\n" for p, _ in chosen), encoding="utf-8")
    print(f"contracts={len(chosen)} estimated_tokens={stats['estimated_tokens']} "
          f"skipped_short={stats['too_short']} skipped_duplicates={stats['duplicates']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
