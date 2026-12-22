# Codex Swarms

Give a clean Git project a goal. Codex proposes up to three teams. One Gemini request per team creates up to three tasks each. Aider edits files using cloud models. The scheduler checks the results, commits them to a local swarm branch and records progress in SQLite. No automatic push or merge.

## Windows quick start

Use PowerShell in the cloned codex-swarms folder. Install Git, Python 3.11–3.13, Node.js and Codex CLI first. Sign in with codex login. Configure your Git author name and email if you have never committed on this machine.

```powershell
git pull --ff-only
python -m pip install aider-install
aider-install
aider --version
codex login status
python -m unittest -v
$swarm = (Resolve-Path .\swarm.py).Path
```

If the installer changed PATH, reopen PowerShell in this folder. Create a key at [OpenRouter](https://openrouter.ai/settings/keys) and a fresh [Gemini key](https://aistudio.google.com/api-keys). Check Gemini pricing and select an available Pro or Flash text model in your project. The model ID below is an example.

```powershell
function Read-SwarmKey($label) {
    $value = Read-Host $label -AsSecureString
    return [System.Net.NetworkCredential]::new("", $value).Password
}
$env:OPENROUTER_API_KEY = Read-SwarmKey "OpenRouter key"
$env:GEMINI_API_KEY = Read-SwarmKey "Gemini key"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
```

Keep that window open. Create a separate demo repository so the swarm never edits its own installation.

```powershell
$demo = Join-Path $HOME ("swarm-demo-" + [guid]::NewGuid().ToString("N"))
git init -b main $demo
Set-Location $demo
git commit --allow-empty -m "Start demo"
python $swarm run "Create a calculator in one self-contained index.html with inline CSS and JavaScript. Use one team and one task."
git diff main HEAD
```

For an existing project, change to its clean Git working directory instead. Use one mission at a time. Keep the controller outside the target project. Inspect all changes before running generated code or merging.

## Control and costs

- Default worker route is [OpenRouter free](https://openrouter.ai/docs/guides/routing/routers/free-router). The selected model can vary. Supply only OPENROUTER_API_KEY for this route. No paid fallback is configured.
- Optional: supply GROQ_API_KEY and pass --groq-free to enable GPT-OSS 120B on Groq. Verify your free plan first. This flag cannot detect or prevent charges on a paid Groq account. With both services, the second attempt goes to Groq.
- Codex and Gemini usage still counts against your plans. The scheduler invokes Codex once for planning and Gemini once per team. Add --review for a final Codex inspection. Worker failures never automatically trigger premium calls. These are invocation limits, not token caps. Aider and Codex may make several requests internally.
- Default --jobs 2, range 1–3. One task per team can run concurrently. Teams should be independent. Use --jobs 1 for ordered dependencies. Each worker gets its assignment, team brief, goal, four short prior reports and up to five assigned files totaling 48 KB. Each gets two attempts. Small self-contained edits work best.
- Default checks require nonempty files, compile Python, parse JSON and run node --check for JS files. HTML and CSS get no functional checks. For real suites install Docker, pull python:3.12-slim or node:22-slim, and add --test python or --test node. Python uses unittest discovery under tests/ and Node uses node --test. Use standard-library projects. The container has a read-only tracked snapshot, no network and a 60-second test limit. New tests can pass without proving the goal. Review the diff.
- Workers use detached Git worktrees and temporary editing folders. Only assigned files are copied back. Worktrees are not security sandboxes. Use trusted repositories without secrets. Assigned sources and some diagnostics go to external model providers. Git hooks and local tools run as you. Shared memory is plaintext under the Git metadata directory. Close the terminal after use to clear session keys.

## Recovery and inspection

Replace 1 with the mission ID printed by run. Use the same test and routing options when resuming on the unchanged swarm branch. Resume starts another worker attempt cycle without paying for another plan. If a parallel job fails, later uncommitted jobs may need to run again.

```powershell
python $swarm list
python $swarm status 1
python $swarm resume 1 --jobs 1
python $swarm review 1
```

The original manual workflow remains available through plan, next, report and review. Use resume on a new untouched plan only if assignments follow the format `a.py,b.py | instructions`. Older free-form plans require manual completion. Avoid mixing manual reports with automatic runs. If a commit fails or you interrupt integration, inspect git status before continuing.

Offline tests simulate model calls and use real temporary Git repositories. Live accounts, Docker and Windows installation are separate checks.
