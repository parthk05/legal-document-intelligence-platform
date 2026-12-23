"""Download a small public sample of CUAD contracts into data/corpus/cuad/.

Source:  Contract Understanding Atticus Dataset (CUAD) v1, The Atticus Project.
         https://zenodo.org/records/4595826
Licence: CC BY 4.0 (attribution required; commercial use allowed).
Content: real, publicly filed (SEC EDGAR) English contracts. Public, so allowed
         in development (CLAUDE.md section 4).

Free: one 106 MB download, no API calls. Safe to re-run: it reuses the zip.

    uv run python scripts/fetch_dev_corpus.py            # 20 contracts
    uv run python scripts/fetch_dev_corpus.py --count 5
"""

from __future__ import annotations

import argparse
import random
import urllib.request
import zipfile
from pathlib import Path

CUAD_URL = "https://zenodo.org/records/4595826/files/CUAD_v1.zip?download=1"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "corpus"
SEED = 20261224  # fixed seed: everyone gets the same sample


def download(url: str, target: Path) -> None:
    if target.exists() and target.stat().st_size > 0:
        print(f"reusing {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {url} (about 106 MB)")
    part = target.with_suffix(".part")
    urllib.request.urlretrieve(url, part)  # noqa: S310 (fixed https URL)
    part.rename(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()

    zip_path = DATA / "_downloads" / "CUAD_v1.zip"
    download(CUAD_URL, zip_path)

    out_dir = DATA / "cuad"
    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        pdfs = sorted(n for n in zf.namelist() if n.lower().endswith(".pdf"))
        if not pdfs:
            raise SystemExit("no PDFs found in the CUAD zip; layout changed?")
        chosen = sorted(random.Random(SEED).sample(pdfs, min(args.count, len(pdfs))))
        lines = ["file\toriginal_path"]
        for name in chosen:
            dest = out_dir / Path(name).name
            dest.write_bytes(zf.read(name))
            lines.append(f"{dest.name}\t{name}")
    (out_dir / "SOURCES.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "LICENCE.txt").write_text(
        "CUAD v1, The Atticus Project, CC BY 4.0.\n"
        "https://zenodo.org/records/4595826\n"
        "Contracts originate from public SEC EDGAR filings.\n",
        encoding="utf-8",
    )
    print(f"wrote {len(chosen)} PDFs to {out_dir}")


if __name__ == "__main__":
    main()
