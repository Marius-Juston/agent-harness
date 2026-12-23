"""What differs between projects: `[tool.devkit]` in the project's pyproject.toml. Everything has a default that fits
the Copier template's layout, so a project only states what it changes. An unknown key is an error, never ignored:
a typo must not silently fall back to a default."""

import dataclasses
import functools
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from devkit.paths import root

# `[tool.devkit.consolidation]`: the review trigger `dev orient` shows (devkit/consolidation.py). Defaults from
# docs/research/architecture-consolidation.md §6 and §8, calibrated on four repositories; a table states only changes.
CONSOLIDATION: dict[str, float | int | str | list[str]] = {
    "growth": 2.0,  # code grew to this many times its size at the last review ...
    "growth_min_loc": 5000,  # ... and by at least this many LOC
    "fp_commits": 100,  # first-parent commits since the last review
    "dormant_k": 30,  # a unit no commit touched in this many first-parent commits is dormant
    # orphaned dormant units (dormant, imported by no active unit), less files a CI workflow, a command table or an
    # active decision names (#634): share of code LOC
    "dormant_share": 0.05,
    "churny_loc": 1000,  # a non-test file over this many LOC ...
    "churny_commits": 30,  # ... changed by at least this many non-merge commits
    "lazy_cycle": 10,  # an import cycle of this many modules
    "lazy_share": 0.10,  # share of import statements inside functions ...
    "lazy_min_imports": 50,  # ... once there are this many imports
    "exclude": ["migrations/*", "*/migrations/*"],  # globs of dynamically loaded trees, never orphaned
    "since": "",  # a commit to count from instead of the newest `Consolidation-Review:` trailer
}

# `[tool.devkit.arch]`: what `dev arch` and the gate's arch stage check (devkit/arch.py). Contracts on the import
# graph, each a `[[tool.devkit.arch.contracts]]` table (none by default), with import-linter's names for two kinds:
# `acyclic_siblings` (`ancestors`: no import cycle among each package's direct submodules) and `forbidden`
# (`source_modules` may not import `forbidden_modules`, directly or through other modules). A pattern names a module
# and its descendants; `*` stands for one name part. Imports inside functions count (they run when called); imports
# under `if TYPE_CHECKING:` never run, so they count only when `type_checking_imports` is true.
# Evidence: docs/research/architecture-grading.md §4.
ARCH: dict[str, object] = {"type_checking_imports": False, "contracts": []}
CONTRACT_KEYS = {"acyclic_siblings": ("ancestors",), "forbidden": ("source_modules", "forbidden_modules")}
MODULE_PATTERN = re.compile(r"(?:\w+|\*)(?:\.(?:\w+|\*))*")

# `[tool.devkit.prices."<model id>"]`: list $ per million tokens that `dev agent-stats --cost` prices with
# (devkit/stats.py). A model is priced only by its exact id (a -YYYYMMDD snapshot suffix ignored), so an older model
# never takes a newer one's prices; unpriced models are listed. Defaults: the pricing page as fetched for
# docs/research/harness-efficiency.md §2 (2026-10-19). A table merges over the defaults, key by key.
PRICE_KEYS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
PRICES: dict[str, dict[str, float]] = {
    model: dict(zip(PRICE_KEYS, p, strict=True))
    for model, p in {
        "claude-opus-5-5": (4.0, 5.0, 8.0, 0.20, 20.0),
        "claude-sonnet-5-5": (2.0, 2.5, 4.0, 0.10, 10.0),
        "claude-haiku-5-5": (0.10, 0.125, 0.20, 0.01, 0.50),
    }.items()
}


@dataclass(frozen=True)
class Config:
    # Directories holding `agents/*.md` and `skills/*/SKILL.md` (a project's `.claude`, or a plugin's root).
    surface: list[str] = field(default_factory=lambda: [".claude"])
    # True when the project has no agents or skills of its own (the harness plugin provides them): an empty surface
    # then passes. Declared, never inferred, so a moved directory still fails the gate.
    surface_optional: bool = False
    ratchets: str = ".devkit/ratchets.toml"
    # Reviewed files that may add a package install command (`<path glob>  # reason` per line); a missing file is empty.
    install_allowlist: str = ".devkit/install-allow.txt"
    decisions: str = ".devkit/decisions.toml"  # durable rules with enforced-by literals (#226); a missing file is none
    research_dir: str = "docs/research"
    papers_dir: str = "docs/research/papers"  # #728: one extraction card per paper (`dev research card`, cite-check)
    generated_dir: str = "docs/generated"
    handoff: str = "docs/HANDOFF.md"
    evals_dir: str = "evals/scenarios"
    research_eval_dir: str = "evals/research"  # `dev eval research` (#590): questions.yaml and gold.json
    area_map: str = ".github/labeler.yml"  # path -> area label map, in actions/labeler format
    # #605: the files `dev release prepare` writes the version into and `publish` requires to agree: a .toml's
    # [project] version, a .json's top-level version, a .yml's first `default: v<version>` line.
    release_files: list[str] = field(default_factory=lambda: ["pyproject.toml"])
    # Plain content: a PR touching only these (with CONTENT_SUFFIXES) is not harness and needs no lead read.
    content: list[str] = field(default_factory=lambda: ["docs/research/", "docs/log/", "docs/questions/"])
    # Backticked repository paths in prose under these prefixes are not checked (their markdown links still are).
    path_check_skip: list[str] = field(default_factory=list)
    quota_cap: int = 95  # weekly all-models percent at which the spawn guard refuses new agents
    # #100: integrate refuses a PR title that is not Conventional Commits (`dev pr` writes one); false turns that
    # refusal and `dev pr-title` off, for a project whose main does not use Conventional Commits subjects.
    conventional_titles: bool = True
    checks_wait_s: int = 900  # how long integrate waits for the checks on a PR head it pushed before it merges
    # #43: one test's limit (pytest-timeout; 0 = none; a test needing more says `@pytest.mark.timeout(n)`), and the
    # deadline of integrate's gate run, past which its whole process group is killed so the gate lock is freed.
    # docs/research/test-suite-design.md §6: the slowest passing test seen was 75 s.
    test_timeout_s: int = 300
    gate_deadline_s: int = 3600
    # #542: how long a gate stage waits on one `gh` call (the weakening stage reading the issue) before it reports
    # the call failed and the gate goes on; a hung read once held the gate slot through a 918 s gate.
    gh_timeout_s: int = 60
    # #385: gate_deadline_s counts from when integrate's gate holds the machine's gate lock; the wait for it (behind
    # at most the running gate, since integrate's goes ahead of queued worker gates) has this bound of its own.
    gate_lock_wait_s: int = 7200
    # #461: how many gates may run at once on this machine (one lock file per slot in the shared state dir). Each
    # gate's pytest workers are half the cores divided among the gates running at that moment (#683), so a lone gate
    # is not slowed by a high setting. Raise it on a machine where gates queue while cores and memory idle;
    # integrate's gate still takes the next free slot ahead of queued worker gates. A gate uses every slot file it
    # finds, so lowering it takes effect once the extra `gate.lock.<n>` files are deleted.
    gate_slots: int = 1
    # #543: the nice level `dev test` and `dev suite-audit` run pytest at (0-19; 0 = as the caller). Linux CFS gives a
    # nice-0 gate about 10x the CPU of a nice-10 process, so heavy non-gate work leaves a gate near its idle speed.
    background_nice: int = 10
    # #381: the bound the guard_bash hook puts on an agent's Bash command that waits without one (an until/while poll
    # loop, `tail -f`, `watch`, `wait`, `gh run watch`, ...): it runs as `timeout <wait_bound_s> bash -c '<command>'`.
    # A command that runs a gate gets the plugin's bounded_wait.py instead: time in the gate queue does not count (#961).
    # The hook reads this key itself (it cannot import devkit); 0 turns the rewrite off.
    wait_bound_s: int = 3600
    # `dev integrate --local-ci` (#76): a required check that has not queued after this long means Actions cannot run.
    local_ci_wait_s: int = 600
    # #531: "actions" waits for GitHub Actions, and stands in (as `--local-ci` does) once a head shows Actions cannot
    # run it (billing block, offline self-hosted runners, no workflow run). "local" never waits on Actions: integrate
    # and the train read each head's checks once, refuse a required check Actions ran and failed, and stand in for
    # the rest at once; for a repository whose Actions minutes run out.
    ci: str = "actions"
    # #531: with ci = "actions", a head with no workflow run after this long means Actions cannot run.
    actions_start_s: int = 20
    # #531: a job queued for a self-hosted runner that the repository's runner list cannot settle (an organisation's
    # repository, a list unreadable, incomplete or without a runner of its labels) is stranded only after this long:
    # scale-from-zero runners take minutes to start. With a listed matching runner offline, actions_start_s applies.
    actions_stranded_s: int = 300
    # `dev integrate --local-ci`: required check context -> the commands (argument lists, run in the merged tree after
    # the gate passed; "{tmpdir}" becomes a fresh empty directory) that stand in for it. [] = the gate alone. A required
    # context without an entry is never posted: integrate refuses instead.
    local_ci: dict[str, list[list[str]]] = field(default_factory=lambda: {"check": []})
    # #386: commands (argument lists, run in order in the merged tree after `dev docs`) that rewrite files a merge
    # cannot, e.g. a ledger line hashing other files: `regenerate = [["uv", "run", "python", "scripts/rehash.py"]]`.
    # Mark each such file `merge=devkit-generated` in `.gitattributes` so merging main keeps one side; integrate then
    # runs these and commits what they changed, as it does for generated docs.
    regenerate: list[list[str]] = field(default_factory=list)
    # #492: the project's own subcommands under `dev`: name -> argument list, e.g.
    # `commands = { coverage = ["python", "-m", "study.coverage"] }`. `dev coverage <args>` runs that list with <args>
    # appended, in the project root, and exits with its code; `dev --help` lists it. A built-in's name is an error.
    commands: dict[str, list[str]] = field(default_factory=dict)
    # #9: the contact address `dev lit read` sends Unpaywall, which asks for one on every call, when UNPAYWALL_EMAIL is
    # unset. "" skips Unpaywall. A shared team or project address, never a person's private one in a public repo.
    contact_email: str = ""
    # Claude Code plugins `dev setup` installs at project scope: "plugin@marketplace" -> marketplace source.
    plugins: dict[str, str] = field(
        default_factory=lambda: {
            "harness-ops@agent-harness": "Marius-Juston/agent-harness",
            "astral@astral-sh": "astral-sh/claude-code-plugins",
        }
    )
    # `dev doctor` (#390): MCP server match (a substring of a configured server's name, command or args) -> the real
    # binaries it needs on PATH, e.g. `mcp_prereqs = { "lean-lsp" = ["rg"] }`. A shell function of that name does not
    # count: the server starts without the shell.
    mcp_prereqs: dict[str, list[str]] = field(default_factory=dict)
    # #829: template `permissions.deny` rules the project removed from .claude/settings.json on purpose, e.g.
    # `settings_deny_skip = ["Bash(git push origin main*)"]`: `dev setup` never re-adds them and `dev doctor` does not
    # flag them missing. Every other template deny rule the file lacks, setup appends (devkit/setup.py SETTINGS_DENY).
    settings_deny_skip: list[str] = field(default_factory=list)
    # #431: workflow -> globs of its copies whose action pins follow it (`dev docs` rewrites them; the gate fails when
    # they lag), e.g. `{ ".github/workflows/ci.yml" = ["template/.github/workflows/*.yml"] }`: Dependabot bumps only
    # the workflows it reads.
    action_pins: dict[str, list[str]] = field(default_factory=dict)
    # #391: changed-path match (an Owns-style glob or path prefix) -> the reviewer agent a review must name, e.g.
    # `{ "src/math/" = "harness-ops:reviewer" }`. integrate refuses a PR touching such a path until the gh user posted a
    # `Verdict: merge` review (board.VERDICT) naming that agent on its head or an ancestor. {} requires none.
    required_reviews: dict[str, str] = field(default_factory=dict)
    # #499: the reviewer agent `dev autopilot` trusts, e.g. "harness-ops:reviewer": it integrates a harness PR (with
    # --harness-ok for that head only) when the gh user's latest Verdict review naming that agent (as required_reviews
    # matches it) says merge on the PR's current head, instead of waiting for the lead to read the diff. Every other
    # integrate check still applies. "" (the default) trusts none: a project opts in.
    autopilot_trust_review: str = ""
    # #940: `dev integrate` (and so `dev autopilot` and a train) files a `type:test` item `tester: #<pr>` for
    # harness-ops:tester after it merges a PR titled `feat...` that changes non-test code. false files none.
    tester_after_feat: bool = True
    consolidation: dict[str, object] = field(default_factory=lambda: dict(CONSOLIDATION))
    arch: dict[str, object] = field(default_factory=lambda: dict(ARCH))
    prices: dict[str, dict[str, float]] = field(default_factory=lambda: {k: dict(v) for k, v in PRICES.items()})


class ConfigError(ValueError):
    pass


COMMAND_NAME = re.compile(r"[a-z][a-z0-9-]*")  # a `[tool.devkit.commands]` name: what `dev <name>` can be typed as


def parse(data: dict) -> Config:
    known = {f.name: f for f in dataclasses.fields(Config)}
    if unknown := sorted(set(data) - set(known)):
        raise ConfigError(f"[tool.devkit]: unknown key(s) {unknown}; known: {sorted(known)}")
    for key, value in data.items():
        want = Config.__annotations__[key]
        kind = getattr(want, "__origin__", want)
        if (isinstance(kind, type) and not isinstance(value, kind)) or (kind is int and isinstance(value, bool)):
            raise ConfigError(f"[tool.devkit] {key} = {value!r}: expected {want}")
    if data.get("ci", "actions") not in ("actions", "local"):
        raise ConfigError(f'[tool.devkit] ci = {data["ci"]!r}: expected "actions" or "local"')
    if data.get("gate_slots", 1) < 1:
        raise ConfigError(f"[tool.devkit] gate_slots = {data['gate_slots']!r}: expected a whole number of at least 1")
    if not 0 <= data.get("background_nice", 10) <= 19:
        raise ConfigError(f"[tool.devkit] background_nice = {data['background_nice']!r}: expected 0 to 19")
    if data.get("wait_bound_s", 0) < 0:
        raise ConfigError(f"[tool.devkit] wait_bound_s = {data['wait_bound_s']!r}: expected seconds, or 0 for no bound")
    if data.get("gh_timeout_s", 60) < 1:
        raise ConfigError(f"[tool.devkit] gh_timeout_s = {data['gh_timeout_s']!r}: expected seconds, at least 1")
    for match, tools in data.get("mcp_prereqs", {}).items():
        if not (isinstance(tools, list) and all(isinstance(t, str) and t for t in tools)):
            raise ConfigError(f"[tool.devkit.mcp_prereqs] {match} = {tools!r}: expected a list of binary names")
    if not all(isinstance(rule, str) and rule for rule in data.get("settings_deny_skip", [])):
        raise ConfigError(f"[tool.devkit] settings_deny_skip = {data['settings_deny_skip']!r}: expected deny rules")
    for source, globs in data.get("action_pins", {}).items():
        if not (isinstance(globs, list) and globs and all(isinstance(g, str) and g for g in globs)):
            raise ConfigError(f"[tool.devkit.action_pins] {source} = {globs!r}: expected a list of path globs")
    for match, who in data.get("required_reviews", {}).items():
        if not (match and isinstance(who, str) and who):
            raise ConfigError(
                f"[tool.devkit.required_reviews] {match!r} = {who!r}: expected a path glob -> reviewer name"
            )
    for argv in data.get("regenerate", []):
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv)):
            raise ConfigError(f"[tool.devkit] regenerate entry {argv!r}: expected a command as a list of arguments")
    for name, argv in data.get("commands", {}).items():
        if not COMMAND_NAME.fullmatch(name):
            raise ConfigError(f"[tool.devkit.commands] {name!r}: expected a command name like `coverage` or `my-check`")
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv)):
            raise ConfigError(f"[tool.devkit.commands] {name} = {argv!r}: expected a command as a list of arguments")
    if "consolidation" in data:
        data = {**data, "consolidation": _consolidation(data["consolidation"])}
    if "prices" in data:
        data = {**data, "prices": _prices(data["prices"])}
    if "arch" in data:
        data = {**data, "arch": _arch(data["arch"])}
    return Config(**data)


def _prices(table: dict) -> dict[str, dict[str, float]]:
    out = {k: dict(v) for k, v in PRICES.items()}
    for model, p in table.items():
        if not isinstance(p, dict) or set(p) - set(PRICE_KEYS):
            raise ConfigError(f"[tool.devkit.prices.{model}]: expected a table of {list(PRICE_KEYS)}")
        out[model] = {**out.get(model, {}), **p}
        ok = set(out[model]) == set(PRICE_KEYS)
        if not ok or not all(isinstance(v, int | float) and not isinstance(v, bool) and v >= 0 for v in p.values()):
            raise ConfigError(f"[tool.devkit.prices.{model}]: expected numbers for {list(PRICE_KEYS)}")
    return out


def _consolidation(table: dict) -> dict:
    if unknown := sorted(set(table) - set(CONSOLIDATION)):
        raise ConfigError(f"[tool.devkit.consolidation]: unknown key(s) {unknown}; known: {sorted(CONSOLIDATION)}")
    for key, value in table.items():
        default = CONSOLIDATION[key]
        if isinstance(default, list):
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        elif isinstance(default, float):
            ok = isinstance(value, int | float) and not isinstance(value, bool)
        else:
            ok = isinstance(value, type(default)) and not isinstance(value, bool)
        if not ok:
            raise ConfigError(f"[tool.devkit.consolidation] {key} = {value!r}: expected {type(default).__name__}")
    return {**CONSOLIDATION, **table}


def _arch(table: dict) -> dict:
    if unknown := sorted(set(table) - set(ARCH)):
        raise ConfigError(f"[tool.devkit.arch]: unknown key(s) {unknown}; known: {sorted(ARCH)}")
    if not isinstance(table.get("type_checking_imports", False), bool):
        raise ConfigError("[tool.devkit.arch] type_checking_imports: expected true or false")
    contracts = table.get("contracts", [])
    if not isinstance(contracts, list) or not all(isinstance(c, dict) for c in contracts):
        raise ConfigError("[tool.devkit.arch] contracts: expected [[tool.devkit.arch.contracts]] tables")
    names: set[str] = set()
    for c in contracts:
        kind, name = c.get("type"), c.get("name")
        where = f"[[tool.devkit.arch.contracts]] {name!r}"
        if kind not in CONTRACT_KEYS:
            raise ConfigError(f"{where}: type {kind!r}; known: {sorted(CONTRACT_KEYS)}")
        if not isinstance(name, str) or not name or name in names:
            raise ConfigError(f"{where}: expected a unique non-empty `name`")
        names.add(name)
        if unknown := sorted(set(c) - {"name", "type", *CONTRACT_KEYS[kind]}):
            raise ConfigError(f"{where}: unknown key(s) {unknown} for type {kind}")
        for key in CONTRACT_KEYS[kind]:
            v = c.get(key)
            if not (isinstance(v, list) and v and all(isinstance(m, str) and MODULE_PATTERN.fullmatch(m) for m in v)):
                raise ConfigError(f"{where}: {key} = {v!r}: expected a list of dotted module names (`*` allowed)")
    return {**ARCH, **table}


DECIMAL = r"0|[1-9][0-9]{0,2}"  # as str(n) writes it: '00' or '007' is not a spelling a person or a file means (#871)


def parse_cap(text: str) -> int:
    """A quota cap percent: a decimal integer 0-100 (surrounding whitespace allowed), else ValueError."""
    t = text.strip()
    if not re.fullmatch(DECIMAL, t) or int(t) > 100:
        raise ValueError(f"quota cap {text!r}: expected an integer percent 0-100")
    return int(t)


def parse_slots(text: str) -> int:
    """A gate slot count: a decimal integer 1-256 (surrounding whitespace allowed), else ValueError."""
    t = text.strip()
    if not re.fullmatch(DECIMAL, t) or not 1 <= int(t) <= 256:
        raise ValueError(f"gate slots {text!r}: expected a whole number 1-256")
    return int(t)


def local_override(path: Path, parse: Callable[[str], int], key: str) -> tuple[int, str]:
    """(value, "local" | "pyproject"): the owner's machine-local override in `path` (`dev quota-cap`, `dev gate-slots`)
    when `parse` accepts it, else `[tool.devkit] <key>`. A corrupt or unreadable override falls back with a warning,
    never an error: a guard or the gate must not lose its setting."""
    try:
        return parse(path.read_text(errors="replace")), "local"
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        print(f"warning: ignoring {path} ({exc}); using [tool.devkit] {key}", file=sys.stderr)
    return getattr(get(), key), "pyproject"


@functools.cache
def get() -> Config:
    path = root() / "pyproject.toml"
    data = tomllib.loads(path.read_text()) if path.exists() else {}
    return parse(data.get("tool", {}).get("devkit", {}))
