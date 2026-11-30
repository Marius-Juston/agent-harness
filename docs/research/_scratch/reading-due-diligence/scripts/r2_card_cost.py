"""#708 round 2 (G3): dollar cost per extraction card, from r2_card_check's measured section sizes and the list
prices in devkit/config.py (claude-opus-5-5: input 4, cache write 5m 5, cache read 0.20, output 20 $/Mtok).

Measured (VERIFIED, r2_card_check_2026-11-30.txt): cited sections per card 960-4,980 tokens, mean 2,596; whole paper
mean 25,593. Card files: 7,543 bytes for 7 cards (wc -c), ~270 output tokens each at 4 chars/token (ASSUMED ratio).
ASSUMED: the card's sections stay in context for TURNS_AFTER more turns (cache reads); output for a card is 2x its
file size in tokens (drafting); a blind checker answers ~CHECK_OUT tokens of open answers per card.
"""

PRICE = {"in": 4.0, "write": 5.0, "read": 0.20, "out": 20.0}  # $ per million tokens
SECTIONS = {"min": 960, "mean": 2596, "max": 4980}
WHOLE = 25593
CARD_OUT = 2 * 7543 // 7 // 4  # tokens drafted per card
TURNS_AFTER = 30
CHECK_OUT = 400
PAGE = (1500 + 1568, 3000 + 1568)  # one rendered PDF page: text + image tokens (Claude PDF docs, via r3)


def cost(tokens_in: int, tokens_out: int, rereads: int = TURNS_AFTER) -> float:
    return (tokens_in * PRICE["write"] + tokens_in * rereads * PRICE["read"] + tokens_out * PRICE["out"]) / 1e6


for k, s in SECTIONS.items():
    print(f"researcher, card from cited sections ({k} {s} tok): ${cost(s, CARD_OUT):.3f}")
print(f"researcher, card from the whole paper ({WHOLE} tok): ${cost(WHOLE, CARD_OUT):.3f}")
for k, s in SECTIONS.items():
    print(f"blind checker, re-read + open answers ({k}): ${cost(s, CHECK_OUT, rereads=10):.3f}")
for p in PAGE:
    print(f"one rendered PDF page ({p} tok) read once more: ${cost(p, 0):.3f}")
print(f"card tokens drafted: {CARD_OUT}")
