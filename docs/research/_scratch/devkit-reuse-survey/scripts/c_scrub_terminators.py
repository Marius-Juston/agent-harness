"""#560: does devkit's scrubbed() inherit the gitleaks terminator allowlist defect that arXiv:2609.02983 §X reports?

The paper reports gitleaks v8.21.2 rules ending in `(?:['|"|\\n|\\r|\\s|\\x60|;]|$)` miss a credential followed by
`,` `)` `]` `}` `&` `/` `>` `?`. devkit/fixloop.py ports that group as the lookahead _GITLEAKS_END. This runs
scrubbed() on one synthetic token per ported prefix rule, followed by each of the 16 terminators the paper probed.
Synthetic tokens only (no real credential).
Run: uv run python docs/research/_scratch/devkit-reuse-survey/scripts/c_scrub_terminators.py
"""

from devkit.fixloop import REDACTED, scrubbed

TOKENS = {  # one synthetic token per rule that carries _GITLEAKS_END, plus three that do not (controls)
    "gcp-api-key": "AIza" + "A" * 35,
    "npm-access-token": "npm_" + "a1" * 18,
    "stripe-access-token": "sk_live_" + "x" * 24,
    "huggingface-access-token": "hf_" + "a" * 34,
    "control: pypi-upload-token (no terminator group)": "pypi-AgEIcHlwaS5vcmc" + "A" * 60,
    "jwt": "eyJ" + "a" * 20 + ".eyJ" + "b" * 20 + "." + "c" * 20,
    "control: github-pat (no terminator group)": "ghp_" + "A" * 36,
    "control: AWS key id (no terminator group)": "AKIA" + "A" * 16,
}
# the 16 terminators of the paper's delimiter probe (Fig. 8): the paper reports gitleaks accepts the first 8 and
# rejects the last 8; devkit's port (_GITLEAKS_END) also rejects ":", so it misses on 9 (8 for jwt, which takes "/")
TERMINATORS = ["", '"', "'", " ", ";", "`", ":", "\t", ",", ")", "]", "}", "&", "/", ">", "?"]


def redacted(line: str, tok: str) -> bool:
    out = scrubbed(line)
    return tok not in out and REDACTED in out


def main() -> None:
    print(f"{'rule':45} " + " ".join(f"{repr(t)[1:-1] or 'EOL':>4}" for t in TERMINATORS))
    misses = 0
    for rule, tok in TOKENS.items():
        row = ["ok" if redacted(f"x={tok}{t}", tok) else "MISS" for t in TERMINATORS]
        if not rule.startswith("control"):
            misses += row.count("MISS")
        print(f"{rule:45} " + " ".join(f"{c:>4}" for c in row))
    print(f"misses on the 5 rules with the terminator group: {misses} of {5 * len(TERMINATORS)}")
    gcp, stripe = TOKENS["gcp-api-key"], TOKENS["stripe-access-token"]
    url = f"https://api.example.com/v1?key={gcp}&next=1"
    print(f"URL query case: {'redacted' if redacted(url, gcp) else 'LEAKED'}")
    print(f"bare call argument case: {'redacted' if redacted(f'client({stripe})', stripe) else 'LEAKED'}")


if __name__ == "__main__":
    main()
