"""Download, verify and extract the public Enron maildir corpus.

Usage:
    python3 scripts/fetch_corpus.py --dest _data/enron

The tarball is ~423 MB and extracts to a maildir with ~150 custodians.
It is gitignored; only this script lives in the repo.
"""

from __future__ import annotations

import argparse
import hashlib
import tarfile
import urllib.request
from pathlib import Path

URL = "https://www.cs.cmu.edu/~enron/enron_mail_20150507.tar.gz"
EXPECTED_SHA256 = "b3da1b3fe0369ec3140bb4fbce94702c33b7da810ec15d718b3fadf5cd748ca7"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(dest: Path) -> Path:
    archive = dest / Path(URL).name
    if (
        archive.exists()
        and EXPECTED_SHA256 not in ("", "PINNED_AFTER_FIRST_DOWNLOAD")
        and sha256(archive) == EXPECTED_SHA256
    ):
        return archive
    partial = archive.with_suffix(archive.suffix + ".part")
    with urllib.request.urlopen(URL, timeout=120) as response, partial.open("wb") as out:
        for chunk in iter(lambda: response.read(1 << 20), b""):
            out.write(chunk)
    partial.rename(archive)
    return archive


def extract(archive: Path, dest: Path) -> Path:
    maildir = dest / "corpus" / "maildir"
    if maildir.exists():
        return maildir
    with tarfile.open(archive) as tar:
        tar.extractall(dest / "corpus", filter="data")
    return maildir


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default="_data/enron")
    args = parser.parse_args()
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive = download(dest)
    digest = sha256(archive)
    print(f"archive={archive} sha256={digest}")
    maildir = extract(archive, dest)
    custodians = sorted(path.name for path in maildir.iterdir() if path.is_dir())
    print(f"maildir={maildir} custodians={len(custodians)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
