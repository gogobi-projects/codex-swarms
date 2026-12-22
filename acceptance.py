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
    if not isinstance(spec, dict) or set(spec) - {"criteria", "steps", "teams", "layout", "owners"}:
        raise ValueError("Expected criteria and optional steps, teams, layout, owners")
    items = spec.get("criteria")
    if not isinstance(items, list) or not 1 <= len(items) <= 12 or not all(
            isinstance(s, str) and 0 < len(s.strip()) <= 500 for s in items):
        raise ValueError("Expected 1-12 specific acceptance criteria")
    if "teams" in spec and (type(spec["teams"]) is not int or not 1 <= spec["teams"] <= 3):
        raise ValueError("Expected 1-3 teams")
    owners = spec.get("owners", {})
    if not isinstance(owners, dict) or (owners and ("teams" not in spec or
            any(type(team) is not int for team in owners.values()) or
            set(owners.values()) != set(range(1,spec["teams"]+1)))):
        raise ValueError("Owners must cover each numbered team")
    layout = spec.get("layout", [])
    if not isinstance(layout,list) or len(layout)>24:
        raise ValueError("Expected up to 24 layout checks")
    for rule in layout:
        if (not isinstance(rule, list) or len(rule)!=3 or rule[0] not in ("center","target","font")
                or not isinstance(rule[1],str) or not re.fullmatch(r"#[a-zA-Z][\w-]*",rule[1])
                or type(rule[2]) is not int or not 1 <= rule[2] <= 500):
            raise ValueError("Expected layout check, #id and pixel limit")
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


def layout_errors(page, rules, width):
    errors = []
    for check, selector, pixels in rules:
        element = page.locator(selector)
        if element.count() != 1 or not element.is_visible():
            errors.append(f"{selector} must be unique and visible")
            continue
        box = element.bounding_box()
        if not box:
            errors.append(f"{selector} has no visible area")
            continue
        if check == "center":
            delta = abs(box["x"] + box["width"]/2 - width/2)
            if delta > pixels:
                errors.append(f"{selector} is {delta:.0f}px off center, maximum {pixels}px")
        elif check == "target" and min(box["width"], box["height"]) < pixels:
            errors.append(f"{selector} target {box['width']:.0f}x{box['height']:.0f}, minimum {pixels}px on both axes")
        elif check == "font":
            size = element.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
            if size < pixels:
                errors.append(f"{selector} font {size:g}px, minimum {pixels}px")
    return [f"Layout at {width}px: " + "; ".join(errors)] if errors else []


def scoreboard(steps, layout):
    """Recognize the Match Point test profile, including existing missions."""
    import benchmark
    return steps == benchmark.SPEC["steps"] and layout == benchmark.SPEC["layout"]


def score_rows(page, width):
    """Stress only rendering after the normal screenshot, in a disposable page."""
    ids = ("home-plus", "home-minus", "away-plus", "away-minus")
    def bounds():
        return [page.locator("#" + name).bounding_box() for name in ids]

    initial = bounds()
    if not all(initial):
        return [f"Layout at {width}px: score buttons must be visible"]
    # Preserve stacked designs. Only side-by-side teams share a control row.
    def span(pair):
        return min(b["x"] for b in pair), max(b["x"]+b["width"] for b in pair)
    left, right = span(initial[:2]), span(initial[2:])
    if min(left[1], right[1]) > max(left[0], right[0]):
        return []
    long_score = "12345678" if width == 1440 else "12345"
    for home, away in ((long_score, "0"), ("0", long_score)):
        for name, value in (("home",home), ("away",away)):
            page.locator("#"+name).evaluate("(el, value) => { el.textContent = value; }", value)
        boxes = bounds()
        if not all(boxes):
            return [f"Layout at {width}px: keep score buttons visible with {home} vs {away}"]
        offset = max(abs(a["y"]-b["y"]) for a,b in zip(boxes[:2],boxes[2:]))
        if offset > 2:
            return [f"Layout at {width}px: control rows misaligned by {offset:.1f}px with "
                    f"Home {home} vs Away {away}. Let the score area fill remaining height "
                    "in both equal-height panels (flex-grow: 1 in a column flexbox). "
                    "Keep numerals centered, wrapping and readable."]
    return []
