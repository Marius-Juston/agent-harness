"""#698: how a table, an equation and an algorithm read in each format dev lit can fetch for an arXiv paper.

For each probe (paper, pattern), print the text after the pattern in arXiv's HTML and PDF as devkit.fulltext parses
them, and say whether the e-print (LaTeX source) holds LaTeX or only wraps a PDF. Fetches go through dev lit's shared
arXiv bucket (1 request per 3 s); the e-print archive is read in memory, never extracted.
Run from the repository root: `uv run python docs/research/_scratch/paper-fidelity/fidelity.py`.
"""

import gzip
import io
import re
import tarfile

from devkit import fulltext, lit

SOURCE_PROBES = {  # the same table rows and equation in the e-print's LaTeX
    "1706.03762": [r"Deep-Att \+ PosUnk", r"\\mathrm\{Attention\}\(Q"],
    "2501.10120": [r"ICLR 2023\s*&"],
}
PROBES = {
    "1706.03762": [r"Deep-Att \+ PosUnk", r"Attention}?\s*\(\s*Q"],  # Table 2 (BLEU, FLOPs); Eq. 1
    "1707.06347": [r"L\s*CLIP\s*\(", r"Algorithm 1"],  # Eq. 7; Algorithm 1
    "2501.10120": [r"ICLR 2023\W+888", r"ACL 2024"],  # Table 2 (dataset statistics); a footnote mark after a year
}


def latex_files(blob: bytes) -> dict[str, str]:
    """name -> text of each .tex file in an e-print (a gzipped tar, or one gzipped .tex), read in memory."""
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            return {
                m.name: tar.extractfile(m).read().decode("utf-8", "replace")
                for m in tar.getmembers()
                if m.isfile() and m.name.endswith(".tex") and m.size < 5_000_000
            }
    except tarfile.TarError:
        return {"main.tex": gzip.decompress(blob).decode("utf-8", "replace")}


def main() -> None:
    c = lit.client()
    for aid, pats in PROBES.items():
        texts = {}
        for kind in ("html", "pdf"):
            status, body = c._fetch_bytes("arxiv", f"https://arxiv.org/{kind}/{aid}")
            ft = None
            if status == 200:
                ft = (
                    fulltext.from_pdf(body, kind)
                    if body.startswith(b"%PDF")
                    else fulltext.from_markup(body.decode("utf-8", "replace"), kind)
                )
            texts[kind] = ft.whole() if ft and ft.words() >= fulltext.MIN_WORDS else ""
        _, src = c._fetch_bytes("arxiv", f"https://arxiv.org/e-print/{aid}")
        tex = latex_files(src) if src[:2] == b"\x1f\x8b" else {}
        body = "\n".join(tex.values())
        wraps_pdf = bool(re.search(r"\\includepdf", body)) and "\\section" not in body
        print(f"== {aid}: e-print {'wraps a PDF, no LaTeX' if wraps_pdf else f'{len(tex)} .tex files'}")
        for pat in SOURCE_PROBES.get(aid, []):
            m = re.search(pat, body)
            print(f"  tex  /{pat}/: {body[m.start() : m.start() + 220].replace(chr(10), ' / ') if m else 'NOT FOUND'}")
        for pat in pats:
            for kind, t in texts.items():
                m = re.search(pat, t)
                shown = t[m.start() : m.start() + 220].replace("\n", " / ") if m else ("NOT FOUND" if t else "NO TEXT")
                print(f"  {kind:4} /{pat}/: {shown}")


if __name__ == "__main__":
    main()
