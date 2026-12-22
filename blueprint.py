"""Validate the commander's plan before any worker is dispatched."""
import json
from pathlib import Path


def command(goal, spec):
    return """Act as product designer and chief engineer. Inspect this project read-only.
Make the architecture, interface, file ownership and visual decisions now. Honor every
user requirement. Scope only what the goal needs. Use the exact team count and file
assignments when provided. Otherwise choose 1-3 independent teams suited to the work.
Give each team 1-5 editable files, each owned by one team. Include tests where allowed.
Give concrete function signatures, DOM IDs, data shapes and error behavior where relevant.
For a UI, specify a distinct art direction, exact palette, hierarchy and type sizes, spacing,
control placement and responsive changes at 390 and 1440px. Set design to null only for
non-UI work. State observable acceptance criteria and decision rationale. No secrets.
Return only one JSON object using this shape. Each team is a string. File entries
use 1-based team numbers. Use short strings, 1-8 items per list and no extra fields.
{"architecture":"stack and boundaries","teams":["responsibility and deliverables"],
"files":[{"path":"file.ext","team":1,"purpose":"what this file implements"}],
"interfaces":["explicit shared contract"],"decisions":["choice and reason"],
"checks":["observable outcome"],"design":{"direction":"visual character",
"palette":"colors and roles","type":"typography scale","layout":"spacing, hierarchy and alignment",
"responsive":"phone and desktop behavior","review":"visible criteria to judge from screenshots"}}
Input: """ + json.dumps(dict(goal=goal, requirements=spec))


def _text(value, field, limit=800):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Invalid commander field: {field}")


def decode(raw, spec):
    from workers import targets
    plan = json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
    if not isinstance(plan, dict):
        raise ValueError("Commander must return an object")
    _text(plan.get("architecture"), "architecture", 1500)
    for field in ("teams", "interfaces", "decisions", "checks"):
        values = plan.get(field)
        if not isinstance(values, list) or not 1 <= len(values) <= (3 if field == "teams" else 8):
            raise ValueError("Invalid commander list: " + field)
        for item in values:
            _text(item, field)
    teams = plan["teams"]
    if len(teams) != spec.get("teams", len(teams)):
        raise ValueError("Team count differs from requirements")
    files = plan.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 15:
        raise ValueError("Expected 1-15 file assignments")
    seen = set()
    for f in files:
        if not isinstance(f, dict) or set(f) != {"path","team","purpose"}:
            raise ValueError("Expected path, team and purpose")
        name = f["path"]
        _text(name,"path",240)
        _text(f["purpose"],"purpose",500)
        if type(f["team"]) is not int or not 1 <= f["team"] <= len(teams):
            raise ValueError("Unknown file owner")
        if targets({"assignment":name+" | check"}) != [name] or name.casefold() in seen:
            raise ValueError("Duplicate or invalid file ownership: " + name)
        seen.add(name.casefold())
    for i in range(1,len(teams)+1):
        if not 1 <= sum(f["team"] == i for f in files) <= 5:
            raise ValueError("Each team needs 1-5 files")
    if spec.get("owners") and {f["path"]:f["team"] for f in files} != spec["owners"]:
        raise ValueError("Commander file ownership differs from requirements")
    design = plan.get("design")
    if design is not None or spec.get("steps") or spec.get("layout") or any(
            p.endswith((".html",".css",".jsx",".tsx")) for p in seen):
        if not isinstance(design, dict):
            raise ValueError("UI projects require a visual design")
        for key in ("direction","palette","type","layout","responsive","review"):
            _text(design.get(key), key)
    if len(json.dumps(plan,ensure_ascii=False)) > 12000:
        raise ValueError("Commander plan exceeds 12000 characters")
    return plan


def assignments(plan, team, jobs):
    from workers import targets
    owned = {f["path"] for f in plan["files"] if f["team"] == team}
    assigned = set()
    for job in jobs:
        names = set(targets({"assignment":job}))
        if names - owned or names & assigned:
            raise ValueError("Assign each owned file exactly once, without crossing team boundaries")
        assigned.update(names)
    if owned != assigned:
        raise ValueError("Missing assignments for " + ", ".join(sorted(owned-assigned)))


def context(state, task):
    """Share contracts but avoid sending other teams' implementation details."""
    from workers import targets
    spec = state.get("contract", {})
    plan = spec.get("blueprint")
    if not plan:
        return spec
    paths = set(targets(task))
    subset = {k:plan[k] for k in ("architecture","interfaces","checks")}
    subset["files"] = [f for f in plan["files"] if f["path"] in paths]
    subset["criteria"] = spec.get("criteria", [])
    if any(Path(p).suffix.lower() in (".css",".scss",".html",".vue",".tsx",".jsx",".svelte")
           for p in paths):
        subset["design"] = plan.get("design")
        subset["layout"] = spec.get("layout", [])
    return subset
