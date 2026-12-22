# Codex Swarms v0.8.3

Start with a clean Git project and a goal. Codex specifies the architecture, team responsibilities, file owners, shared interfaces, decisions and acceptance checks. For web interfaces it also defines the visual direction, colors, typography, layout and responsive behavior. Gemini divides each team's work into up to three assignments. The scheduler checks file coverage and ownership before dispatch, then checks and commits worker changes on a local swarm branch. No automatic push or merge.

New missions keep the original plan in SQLite. Run `python $swarm status 1` to inspect the plan, assignments, recovery history and worker timings. Workers receive the shared interfaces, checks and their file responsibilities. UI files also get the design and layout rules. Existing missions retain their original contracts. A malformed plan or assignment list gets one correction attempt within budget.

Independent workers can start Gemini review as soon as each patch is ready, up to --jobs concurrent calls. Commits remain serialized. A reassigned task discards its stale result. Use --jobs 1 to reduce request bursts. CSS reviews include the pre-edit stylesheet for assigned files up to 12,000 characters so the reviewer can see shared selectors.

## Adaptive free workers

The benchmark now enables adaptive routing by default. For other projects pass `--adaptive` to run or resume. This enables direct mode for that invocation. Repeat the flag on resume. The controller queries the public OpenRouter model catalog once per invocation, without sending project content or credentials. It selects text models with a `:free` ID, zero listed prompt and completion prices and at least 32K context. Named routes exclude tool-call specialists and models advertising fewer than 2048 completion tokens. The fallback is `openrouter/free`. No paid OpenRouter route is selected.

Adaptive requests respect advertised completion limits and only send reasoning settings to named models that advertise support. HTTP 400 and 429 rejections count as calls and release unused output reservations. Workers share a cooldown within each invocation. A reported daily limit or wait over ten seconds pauses OpenRouter requests. Short waits use the reported delay with a two-second minimum. Only timing and fixed error categories are retained from provider error responses.

To continue a paused benchmark, enter its generated folder and run `python "$HOME\Documents\codex-swarms\swarm.py" resume 1 --jobs 1 --rounds 2 --adaptive --flash-retry` with the Gemini model environment variable set to a supported Flash-Lite model. Omit `--flash-retry` to keep all implementation on free routes.

The scheduler favors low latency and Gemini-approved work by file extension. A failed model is deprioritized for the run. A second attempt chooses a different free route when available. The fallback router can select the same underlying model. Pass `--flash-retry` to allow Flash-Lite for second attempts instead, or `--fast` to use Flash-Lite for all edits. Both consume Gemini quota. The controller still uses Gemini for planning and review.

Each direct edit attempt has up to 60 seconds for all its model requests combined. With both `--adaptive` and `--flash-retry`, an unproven free route gets 25 seconds before fallback. A route with an approved edit among its last three samples for that extension retains the full window. A separate Python process handles HTTP so a slow response can be stopped. The controller prints progress every ten seconds during direct edits, task reviews and Codex calls. The deadline excludes setup, local checks and review. A terminated client cannot guarantee remote cancellation. Unknown output usage retains its reservation. OpenRouter receives a 512-token reasoning request where supported and a total output cap of 4096 for edits or 6144 for new files.

The most recent 500 model, extension, duration and outcome samples are shared locally in `$HOME/.codex-swarms/routing.sqlite`. Delete that file between runs to clear the history. The summary estimates free output share using reported direct worker tokens less known OpenRouter reasoning. It excludes planning, review and unmeasured requests. It cannot establish the fraction of accepted code or provider charges.

Mixed spacing and accessibility corrections can run together when there is one HTML file and one stylesheet. Changes are still checked and committed individually.

## Resuming interrupted work

Enter the existing project directory, then run `python $swarm status 1` and `python $swarm resume 1 --jobs 2 --rounds 2` with your chosen worker settings. Each resume starts a fresh budget. Use `$env:SWARM_DIRECT = "1"` for OpenRouter free workers or add --fast for Gemini Flash-Lite edits. The benchmark launcher always starts a new project.

Independent teams can now retry or start their next assignment while other teams are still working. Direct OpenRouter edits request minimal reasoning where supported. New HTML files with an initial !DOCTYPE html> have the missing opening bracket restored before review.

When a model budget expires, the controller can save checked but unintegrated candidate files in the local Git metadata database. Only candidates for the same commit and assignment are reused. They still go through checks and review. Status lists saved candidate task IDs. Treat the database as private source code. This does not recover edits discarded by older releases or protect against forced termination.

## Match Point benchmark

Run `python "$HOME\Documents\codex-swarms\benchmark.py"` in PowerShell to create a fresh local Git repository under Documents. The launcher checks for Git, Node, Codex, Playwright with Chromium, GEMINI_API_KEY and OPENROUTER_API_KEY. Sign in to Codex first. GEMINI_MODEL defaults to gemini-3.5-flash-lite in the launcher. Review provider access and billing before running. No push or merge is performed.

Codex plans two teams. Gemini assigns and reviews the work. Direct OpenRouter free workers build the scoreboard. The optional --fast flag uses Flash-Lite for edits and skips OpenRouter. The benchmark uses two simultaneous jobs, two correction rounds, up to 24 model calls, 48,000 direct API output tokens and a 300-second dispatch deadline. Each invocation starts a new project. To continue a paused project, enter the printed directory and use the normal resume command with the same worker settings.

The benchmark checks a new profile at 390px and 1440px. Each profile runs 25 actions and assertions including increment, decrement, zero floor, reload and reset. Each width also gets eight layout checks. Reset must be within 20px of the horizontal center, all five controls must be at least 44px on each axis, and both scores must use at least 56px type. After capturing screenshots the controller temporarily changes only the displayed scores in the disposable page. It compares both pairs of button positions with eight digits versus zero on desktop and five versus zero on mobile, then swaps sides. Side-by-side teams must align within two pixels. This also runs on resumed missions with the same benchmark steps and layout rules. Stacked teams are exempt. Codex must separately approve the desktop and phone screenshots against the saved design. Browser failures return for correction before Codex review. Approval requires all checks, evidence of commits from both teams, and a positive Codex verdict. A failed live run counts as a failed benchmark. Simulated tests do not establish live model performance.

## Freeze acceptance criteria before work

For any new run, Codex's original team briefs are saved separately from mutable assignments. Pass --acceptance PATH to run for additional requirements. The file is read from the calling directory before Git root resolution. Its contents are saved in SQLite and reused on resume. Inspect them with status. Existing missions use their existing goals and have no retroactive contract.

Example for a static site with a root index.html

```json
{
  "criteria": ["Increment by one and preserve the value on reload."],
  "teams": 2,
  "owners": {"index.html": 1, "styles.css": 1, "app.js": 2},
  "layout": [["target", "#plus", 44], ["font", "#count", 56]],
  "steps": [["text", "#count", "0"], ["click", "#plus"], ["reload"], ["text", "#count", "1"]]
}
```

Only criteria are required. Optional owners map every editable path to a team number starting at 1 and require teams. Layout rules accept center (maximum horizontal offset from viewport center), target (minimum width and height) or font (minimum size), a simple #id and an integer pixel limit. A team count requires disjoint initial file ownership and matching contributions. Steps accept click, fill, text and reload. Use simple #id selectors, strings for inputs and exact visible text. Explicit steps replace the built-in expense tracker probe. No executable code is accepted in the file. Requirements and test values are sent to providers. Do not include private data. Use ordinary --test node or --test python for Docker tests.

## Run limits

Run and resume each start a fresh budget. Default limits are --max-calls 30, --max-output-tokens 48000 and --max-seconds 300. A Gemini or OpenRouter request, including each retry, counts as one call. Codex and Aider each count once per CLI invocation regardless of their internal requests. The output budget limits direct API generation only. It excludes input tokens and CLI token usage. Concurrent calls reserve their maximum output before sending. Known unused tokens return to the pool. Missing usage and transport errors can consume the entire reservation. These are not billing limits.

The controller pauses before starting Codex final review with less than 20 seconds left. Resume the same mission for another review window. A review timeout preserves completed tasks and withholds approval.

The deadline stops new provider calls and limits provider timeouts. In-flight I/O, individual checks, Git operations and cleanup can finish later. A third identical patch following two consecutive rejections in the same recovery family pauses before another Gemini review. Inspect status before explicitly renewing with --retry-blocked. Other independent work can still finish.

## Verify without model calls

From a project folder that you trust, run one of these PowerShell commands. No Git repository or Gemini credentials are required for local verification.

```powershell
$swarm = "$HOME\Documents\codex-swarms\swarm.py"
python $swarm verify --test node --trusted-local
python $swarm verify --test python --trusted-local
```

Choose the suite that matches the project. Local mode runs project code directly with your user permissions and may modify files or use the network. Only use it with reviewed code. Use Node 22 or newer for the built-in test runner, or Python unittest discovery under tests/. Install any trusted project dependencies separately. Node discovery also includes tests/test_*.js, .cjs and .mjs. Use descriptive test names distinct from file paths.

For untrusted code, omit --trusted-local. This requires a Git working tree, Docker and a pre-pulled node:22-slim or python:3.12-slim image. The snapshot contains tracked files, including their current edits. Stage new tests with Git first. Standalone verification does not change mission status.

For automated runs, add --test node or --test python on every run and resume to use Docker checks before patch review, during integration and before final review. The default remains syntax checks. Worker changes are staged in their temporary checkout before creating the snapshot, so newly created files are included. Empty and all-skipped suites fail. Passing counts reach reviewers. Up to three shortened failed test names reach retries, so keep secrets out of test names. Failed checks can trigger further worker and recovery requests. Suite mode assumes the full suite can pass after each task. Choose independent assignments accordingly.

## Review context

Gemini receives the diff plus complete proposed source for assigned JavaScript, TypeScript and Python files that fit a shared 16,000-character budget per task. Larger files retain diff-based review. This can increase Gemini input usage and sends unchanged lines from those files to Google. Keep secrets out of assigned files. Review context stays in memory. Interrupted candidates may be stored separately as described above.

## Revision planning and team evidence

The controller checks proposed revision paths against mission ownership before scheduling work. Multiple corrections for one path become one assignment. A multi-file request is split by owner with the same instructions scoped to each file. A round can touch up to three distinct files. Resume uses the saved rejection if planning failed on the same commit.

Codex receives team IDs, assignment excerpts and commit IDs from matching Git history. Each team includes a count and up to six sample contributions, retaining early work even after many revisions. Verification without a change does not count as a commit. These records show which scheduled workstreams contributed code. They cannot establish that different models or people wrote it.

## Storage recovery

For expense tracker missions with an explicit app.js storage recovery assignment, the desktop browser check opens another page on the same disposable test origin. It denies localStorage access during startup, expects an inline unavailable message and Retry button instead of an empty ledger, restores access, and clicks Retry. It adds $10 to the recovered $75 ledger and checks for all three entries and $85 after reload. The normal screenshots still show $75. This check assumes English status text and a standard button. It does not simulate a full disk or every storage failure.

## Layout corrections

When feedback looks layout-only and there is one assigned stylesheet, the scheduler routes the correction directly to that file. This skips one planning call. Gemini still reviews the patch and Codex still checks the result. Routing uses keywords and can misclassify mixed feedback.

The expense tracker probe checks the fourth column against the viewport and clipping ancestors after reload. It compares desktop header and cell text positions. The populated 390px page is also resized to 391px and 430px for extra checks without extra model calls. The probe assumes a conventional four-column history table. Custom markup may need different checks.

## Resuming a rejected build

With correction rounds available and no pending tasks, resume uses the saved rejection for the current commit to schedule the first correction immediately. Use --rounds 0 to request a fresh inspection instead. Each width also gets eight layout checks. Reset must be within 20px of the horizontal center, all five controls must be at least 44px on each axis, and both scores must use at least 56px type. After capturing screenshots the controller temporarily changes only the displayed scores in the disposable page. It compares both pairs of button positions with eight digits versus zero on desktop and five versus zero on mobile, then swaps sides. Side-by-side teams must align within two pixels. This also runs on resumed missions with the same benchmark steps and layout rules. Stacked teams are exempt. Codex must separately approve the desktop and phone screenshots against the saved design. Browser failures return directly for correction. Codex must still approve the passing build. The expense tracker check measures form controls against the phone viewport and clipping ancestors before interaction and after reload. CSS workers can see related HTML in full up to 6,000 characters.

For small existing files (up to 24 KB combined), a direct worker reporting no changes goes straight to Gemini verification. A failed verification still requires correction.

## Fast mode and timing

For a previously initialized mission, run these commands in the target project after pulling the update.

```powershell
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
python $swarm resume 1 --jobs 2 --rounds 1 --fast
```

The optional --fast flag on run and resume uses Gemini Flash-Lite for both editing attempts, including the first one. It bypasses Aider, Groq and OpenRouter. It requires the existing Gemini key and a supported Flash-Lite model. It sends assigned source and related excerpts to Google and uses additional Gemini quota. Check billing before enabling it. Gemini patch review and Codex final inspection remain mandatory. A malformed Gemini verdict gets one more review of the same patch. Persistent invalid verdicts still pause integration.

New plans ask Gemini to estimate output and split large tasks in the existing planning request. The 1,500-token target is advisory. Workers retain complete editable files while related files contribute up to 1,600 characters each, selected by assignment terms and interface markers. The scheduler still serializes dependent tasks.

Each run prints wall time and appends measurements to swarm-metrics.jsonl in the Git metadata directory. Compare Run total across equivalent missions. Stages overlap and must not be added together. Direct API calls include counters when providers return them. OpenRouter completion counts may include reasoning. Gemini reports thoughts separately. CLI tools report elapsed time only. Metrics omit prompts, code, credentials and response text. Previously completed runs cannot be measured retroactively.

## Upgrade an existing mission

From the existing target repository on its swarm branch, with the API keys set, use PowerShell.

```powershell
git -C "$HOME\Documents\codex-swarms" pull --ff-only
python -m pip install "playwright>=1.48"
python -m playwright install chromium
$swarm = "$HOME\Documents\codex-swarms\swarm.py"
$env:SWARM_DIRECT = "1"
python $swarm resume 1 --jobs 1 --rounds 1
```

Completed v0.1 tasks stay committed. Resume evaluates their integrated result and sends any new patches through Gemini before committing. Rejected patches go through the recovery process below. Codex evaluates the combined result. Only explicit approval with passing automated checks yields APPROVED for that commit. A rejection queues up to three scoped fixes per round. The default is one correction round, with a maximum of two. Use --rounds 0 for final inspection without automatic follow-up assignments. Pending tasks still run. Status shows the last verdict and commit. A resume may incur new review charges even on unchanged code.

## Recover a truncated worker response

Direct mode uses OpenRouter first. With --flash-retry the second attempt sends the task, assigned files and related excerpts to the configured Gemini Flash-Lite model. This consumes Gemini quota and may cost money on a billed project. It requires gemini-3.5-flash-lite or gemini-3.1-flash-lite. Without this flag direct retries stay on OpenRouter. Two truncated responses pause that task instead of spending more requests on reassignment. On an unchanged response, Gemini can verify existing work against the assignment before a task closes without a commit. Final review still runs.

Related tasks sharing one recovery budget run serially. For an already exhausted mission, use --retry-blocked once to renew the affected budgets. Prior history remains visible.

```powershell
$env:SWARM_DIRECT = "1"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
python $swarm resume 1 --jobs 1 --rounds 1 --retry-blocked --flash-retry
```

## Recovery after worker rejection

The scheduler records failed submissions in the local SQLite database. The first rejection supplies corrective feedback. The second asks Gemini to rewrite the assignment. The third requests smaller tasks. The fourth starts a fresh worker with an alternate strategy. Workers can share the same model provider. The fifth asks Codex for a recovery plan. At six failures the affected task and its descendants pause, sharing one limit. Independent teams on disjoint files can still commit. This budget is separate from --rounds, which controls integrated revisions.

A manager may identify a correct subset after repeated rejection. A separate Gemini review must approve the complete patch against that narrower scope before any partial commit. Remaining work is queued or added to a pending file owner. The final browser and Codex checks still apply. Automated recovery cannot guarantee convergence. Provider, configuration and invalid planning errors may pause a task early. Gemini retries temporary server failures. Resuming starts new worker attempts and can incur more review usage.

Use `python $swarm status 1` for history. Normal resume preserves recovery counts. Only after inspecting a persistent blocker, use `python $swarm resume 1 --jobs 1 --retry-blocked` to renew exhausted budgets. Earlier versions did not save individual rejected patches or retry counts. Upgrades start counting from the first new failure.

## Browser checks

For static apps with index.html in the root, Playwright loads tracked assets at a synthetic origin in a fresh Chromium context. It blocks external asset requests and checks blank pages, JS exceptions and horizontal overflow. Codex gets desktop and mobile viewport screenshots. Goals containing "expense tracker" get independent 1440px and 390px profiles, each with $100 income and $25 expense. Both names and a visible 75 are checked before and after reload. Table checks expect Date, Description, Type and Amount cells in that order. Codex receives full-page screenshots after reload. It assumes a standard form, select and number input. Custom controls, server apps and external dependencies can fail these checks. Other projects need their own functional suites. Browser automation is not a security sandbox. Review only trusted projects.

Run the optional browser fixture from the controller folder after installing Chromium.

```powershell
$env:SWARM_BROWSER_TEST = "1"
python -m unittest test_quality.Gates.test_browser -v
Remove-Item Env:SWARM_BROWSER_TEST
```

## Windows quick start

Use PowerShell in the cloned codex-swarms folder. Install Git, Python 3.11–3.13, Node.js and Codex CLI first. Sign in with codex login. Configure your Git author name and email if you have never committed on this machine.

```powershell
git pull --ff-only
python -m pip install "playwright>=1.48"
python -m playwright install chromium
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
- Codex plans once and reviews each integrated candidate. Gemini plans per team, checks each worker diff and translates final rejections into corrective tasks. Review is mandatory for run and resume. Each review adds usage. No token savings are guaranteed. Retry limits apply per invocation.
- Set $env:SWARM_DIRECT = "1" for direct free OpenRouter edits without Aider. Workers also receive short excerpts of previously completed HTML, CSS and JS files. Worker diffs go to Gemini. Codex receives screenshots for root index.html projects.
- Default --jobs 2, range 1–3. One task per team can run concurrently. Teams should be independent. Use --jobs 1 for ordered dependencies. Each worker gets its assignment, team brief, goal, four short prior reports and up to five assigned files totaling 48 KB. Each gets two attempts. Small self-contained edits work best.
- Default checks require nonempty files, compile Python, parse JSON and run node --check for JS files. Root index.html projects also get browser checks described above. For real suites install Docker, pull python:3.12-slim or node:22-slim, and add --test python or --test node. Python uses unittest discovery under tests/ and Node uses node --test. Use standard-library projects. The container has a read-only tracked snapshot, no network and a 60-second test limit. New tests can pass without proving the goal. Review the diff.
- Workers use detached Git worktrees and temporary editing folders. Only assigned files are copied back. Worktrees are not security sandboxes. Use trusted repositories without secrets. Assigned sources and some diagnostics go to external model providers. Git hooks and local tools run as you. Shared memory is plaintext under the Git metadata directory. Close the terminal after use to clear session keys.

## Recovery and inspection

Replace 1 with the mission ID printed by run. Use the same test and routing options when resuming on the unchanged swarm branch. Resume starts another worker attempt cycle without paying for another plan. If a parallel job fails, later uncommitted jobs may need to run again.

```powershell
python $swarm list
python $swarm status 1
python $swarm resume 1 --jobs 1
python $swarm resume 1 --rounds 0
```

The original manual workflow remains available through plan, next, report and review. Use resume on a new untouched plan only if assignments follow the format `a.py,b.py | instructions`. Older free-form plans require manual completion. Avoid mixing manual reports with automatic runs. If a commit fails or you interrupt integration, inspect git status before continuing.

Offline tests simulate model calls and use real temporary Git repositories. Live accounts, Docker and Windows installation are separate checks.
