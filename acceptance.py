"""Frozen project requirements. Browser steps are data, never model-written commands."""
import json
from pathlib import Path
import re


def load(path):
    if not path:
        return {}
    raw = Path(path).read_text(encoding="utf-8-sig")
    if len(raw) > 12000:
        raise ValueError("Acceptance file exceeds 12000 characters")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or set(spec) - {"criteria", "steps", "teams"}:
        raise ValueError("Expected criteria, optional steps and optional teams")
    items = spec.get("criteria")
    if not isinstance(items, list) or not 1 <= len(items) <= 12 or not all(
            isinstance(s, str) and 0 < len(s.strip()) <= 500 for s in items):
        raise ValueError("Expected 1-12 specific acceptance criteria")
    if "teams" in spec and (type(spec["teams"]) is not int or not 1 <= spec["teams"] <= 3):
        raise ValueError("Expected 1-3 teams")
    steps = spec.get("steps", [])
    if not isinstance(steps, list) or len(steps) > 40:
        raise ValueError("Expected up to 40 browser steps")
    for step in steps:
        if (not isinstance(step, list) or not step or
                not all(isinstance(x, str) and len(x) <= 240 for x in step) or
                len(step) != {"reload":1,"click":2,"fill":3,"text":3}.get(step[0]) or
                (len(step)>1 and not re.fullmatch(r"#[a-zA-Z][\w-]*", step[1]))):
            raise ValueError("Invalid acceptance step. Use click, fill, text with #id, or reload")
    if steps and not any(step[0]=="text" for step in steps):
        raise ValueError("Browser steps need at least one text assertion")
    return spec


def exercise(page, steps):
    for index, step in enumerate(steps, 1):
        action = step[0]
        try:
            if action == "reload":
                page.reload(timeout=5000)
                continue
            el = page.locator(step[1])
            if action == "click":
                el.click(timeout=2500)
            elif action == "fill":
                el.fill(step[2], timeout=2500)
            elif action == "text":
                el.wait_for(state="visible", timeout=2500)
                page.wait_for_function(
                    "([id, text]) => document.querySelector(id)?.innerText.trim() === text",
                    arg=step[1:], timeout=2500)
            else:
                raise ValueError("Invalid action")
        except Exception as exc:
            raise ValueError(f"Acceptance step {index} failed: {json.dumps(step)}") from exc


def validate_teams(contract, teams, rows):
    if not contract.get("teams"):
        return
    import workers
    if len(teams) != contract["teams"]:
        raise ValueError("Commander team count conflicts with the acceptance file")
    owners = {}
    for team, _, assignment in rows:
        for path in workers.targets({"assignment":assignment}):
            if owners.setdefault(path.casefold(), team) != team:
                raise ValueError(f"Teams cannot share editable path {path}")
