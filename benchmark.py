"""Start one fresh two-team scoreboard benchmark without touching existing missions."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

GOAL = ("Build Match Point, a responsive, accessible two-player scoreboard. "
        "Team 1 owns index.html and styles.css. Team 2 owns app.js. "
        "Exactly two independent teams, no other editable files. Use vanilla JS and no external assets. "
        "Include a deferred app.js script and link styles.css. The controller runs the acceptance tests.")
SPEC = {
    "teams": 2,
    "owners": {"index.html":1, "styles.css":1, "app.js":2},
    "layout": [["center","#reset",20], ["font","#home",56], ["font","#away",56]] +
              [["target", "#"+name, 44] for name in
               ("home-plus","home-minus","away-plus","away-minus","reset")],
    "criteria": [
        "Design a cohesive sports scoreboard. Center Reset directly below the score panels "
        "within 20px of viewport center. Use 44px minimum controls and 56px minimum score type. "
        "Use distinct accessible team accents, clear labels and a deliberate spacing scale.",
        "When side by side, align both teams' controls even if only one score wraps. "
        "Let score areas grow equally and center the numerals. Test 12345678 vs 0 on desktop "
        "and 12345 vs 0 on phones, then swap the teams.",
        "Use numeric-only #home and #away score displays. Both start at 0.",
        "Use labelled buttons #home-plus, #away-plus, #home-minus, #away-minus. Scores never go below 0.",
        "Persist both scores in localStorage. #reset immediately resets both scores and the saved state.",
        "Show both teams and reachable controls without horizontal page scrolling at 390px and 1440px."
    ],
    "steps": [
        ["text","#home","0"], ["text","#away","0"],
        ["click","#home-minus"], ["text","#home","0"],
        ["click","#home-plus"], ["click","#home-plus"], ["click","#away-plus"],
        ["reload"], ["text","#home","2"], ["text","#away","1"],
        ["click","#away-minus"], ["click","#away-minus"], ["text","#away","0"],
        ["click","#home-minus"], ["text","#home","1"], ["click","#away-plus"],
        ["click","#reset"], ["text","#home","0"], ["text","#away","0"],
        ["reload"], ["text","#home","0"], ["text","#away","0"],
        ["click","#home-plus"], ["text","#home","1"], ["text","#away","0"]
    ]
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="Use Flash-Lite instead of OpenRouter for edits")
    parser.add_argument("--flash-retry", action="store_true", help="Allow Flash-Lite on second attempts")
    parser.add_argument("--parent", type=Path, default=Path.home()/"Documents")
    args = parser.parse_args()
    env = os.environ.copy()
    env["SWARM_DIRECT"] = "1"
    env.setdefault("GEMINI_MODEL", "gemini-3.5-flash-lite")
    keys = ["GEMINI_API_KEY"] + ([] if args.fast else ["OPENROUTER_API_KEY"])
    missing = [k for k in keys if not env.get(k)]
    missing.extend(cmd for cmd in ("git", "codex", "node") if not shutil.which(cmd))
    if missing:
        raise SystemExit("Missing prerequisites: " + ", ".join(missing))
    from playwright.sync_api import sync_playwright
    import workers
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=env.get("SWARM_CHROMIUM") or None, env=workers.env())
        browser.close()
    args.parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="match-point-", dir=args.parent)).resolve()
    print("New benchmark folder:", folder, flush=True)
    def git(*cmd):
        subprocess.run(["git", *cmd], cwd=folder, check=True, env=workers.env())
    git("init", "-b", "main")
    git("config", "user.name", "Swarm Benchmark")
    git("config", "user.email", "benchmark@example.invalid")
    git("commit", "--allow-empty", "-m", "Empty benchmark baseline")
    spec = folder / ".git" / "acceptance.json"
    spec.write_text(json.dumps(SPEC, indent=2), encoding="utf-8")
    cmd = [sys.executable, str(Path(__file__).with_name("swarm.py").resolve()), "run",
           GOAL, "--acceptance", str(spec), "--jobs", "2", "--rounds", "2",
           "--max-output-tokens", "48000", "--max-calls", "24", "--max-seconds", "300"]
    if args.fast:
        cmd.append("--fast")
    else:
        cmd.append("--adaptive")
        if args.flash_retry:
            cmd.append("--flash-retry")
    raise SystemExit(subprocess.run(cmd, cwd=folder, env=env).returncode)


if __name__ == "__main__":
    main()
