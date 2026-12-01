"""Grade every dev eval scenario against an empty transcript (a 'nop' agent that does nothing), #837.
A scenario that passes here passes without any action, as Harbor's nop agent would show. Zero model calls."""

from devkit import evals

empty = {"commands": [], "reads": [], "tools": [], "final": "", "edits": []}
scs = evals.load([])
passing = [sc["name"] for sc in scs if not evals.grade(sc, empty)]
print(f"scenarios {len(scs)}; pass with no action: {len(passing)}")
for n in passing:
    print("  ", n)
