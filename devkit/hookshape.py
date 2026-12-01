"""The shape Claude Code reads a "hooks" object in: settings.json, a plugin's hooks/hooks.json or its manifest. A file
that parses can still hold `"hooks": []` or a string where the matcher groups go; the gate's settings check and `dev
setup` name such a place instead of raising AttributeError or saying ok (#830)."""

JSON_KIND = {dict: "an object", list: "an array", str: "a string", bool: "a boolean", type(None): "null"}


def kind(value: object) -> str:
    """The JSON type of a parsed value, as a phrase ("an object", "a number")."""
    return JSON_KIND.get(type(value), "a number")


def hook_shape(data: object, paths_ok: bool = False) -> list[str]:
    """Why a parsed file's "hooks" is not what Claude Code reads (an object mapping each event to an array of matcher
    groups, each an object whose "hooks" is an array of objects with a string "command" and string "args"), one line
    per place; [] when it is or there is none. `paths_ok`: a plugin manifest may name hook files instead."""
    if not isinstance(data, dict):
        return [f"the file is {kind(data)}, not an object"]
    hooks = data.get("hooks", {})
    if paths_ok and (isinstance(hooks, str) or (isinstance(hooks, list) and all(isinstance(h, str) for h in hooks))):
        return []
    if not isinstance(hooks, dict):
        return [f"hooks is {kind(hooks)}, not an object of events"]
    out = [f"hooks.{e} is {kind(g)}, not an array of matcher groups" for e, g in hooks.items() if type(g) is not list]
    for event, groups in hooks.items():
        for i, group in enumerate(groups if isinstance(groups, list) else []):
            inner = group.get("hooks", []) if isinstance(group, dict) else None
            if not (isinstance(inner, list) and all(isinstance(h, dict) and _strings(h) for h in inner)):
                out.append(f"hooks.{event}[{i}] is not a matcher group: an object whose hooks is an array of objects")
    return out


def _strings(hook: dict) -> bool:
    """A hook object's "command" is a string and its "args" an array of strings, when given."""
    args = hook.get("args", [])
    return isinstance(hook.get("command", ""), str) and isinstance(args, list) and all(isinstance(a, str) for a in args)
