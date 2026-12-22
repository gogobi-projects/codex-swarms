# Codex Swarms

A supervised, single-machine development queue for one Git working tree at a time.
Codex CLI inspects the project in read-only mode and produces up to three ordered team briefs.
A separate Gemini Pro request per team breaks each brief into up to three tasks.
You start each Freebuff session and record the result. Codex reviews the actual working tree
against the starting commit after all reports are in. No automatic merge, push or deployment.

## Setup (PowerShell 7)

Install Python 3.11+, Git, Node.js and the two CLIs if missing.

```powershell
npm install -g @openai/codex freebuff
codex login
python -m unittest -v
$swarm = (Resolve-Path ./swarm.py).Path
```

Run the last two lines in the extracted project folder. Then change directories to
the Git project you want to work on. Use a clean branch with at least one commit.
Only use trusted projects that you can share with these providers.
Choose an available text Pro model from https://ai.google.dev/gemini-api/docs/models
and check your project's quota and pricing. The ID below is an example.
Use a fresh restricted key from https://aistudio.google.com/apikey.

```powershell
$env:GEMINI_MODEL = 'gemini-3.1-pro-preview'
$env:GEMINI_API_KEY = Read-Host 'Gemini key' -MaskInput
try {
    python $swarm plan "Add a health endpoint and a regression test"
} finally {
    Remove-Item Env:GEMINI_API_KEY
}
```

The goal and Codex briefs go to Gemini, including any project details in those briefs.
The key is sent to Google in a header and removed from the Codex child environment.
Keep credentials out of prompts, reports and files. Provider usage may incur charges.

## Run one mission

Use the printed mission ID in place of 1. Task IDs are global and appear in each handoff.

```powershell
python $swarm list
python $swarm status 1
python $swarm next 1
```

Read the prompt, then copy it with `python $swarm next 1 | Set-Clipboard`.
Start `freebuff` yourself in the same project, sign in if prompted, paste the prompt,
and supervise the session. Inspect the diff and tests. Exit Freebuff and record the
actual outcome, replacing both IDs and the example text below.

```powershell
python $swarm report 1 1 "Implemented GET /health. Smoke test passed."
python $swarm next 1
```

Repeat until all tasks have reports. If blocked, keep the current task open.
Run `python $swarm review 1` and inspect the verdict. You can revise and run review again.
Stay on the same branch through review. Do not overlap missions in the same working tree.

## Memory and limits

The CLI stores goals, base commits, briefs, assignments, reports and the latest review
in swarms.sqlite under the Git metadata directory. The database is local and unencrypted.
Freebuff receives a snapshot via your prompt. Later Gemini leaders see earlier assignments
during planning. Codex sees all reports at review. This is sequential, with no background
workers or automatic synchronization across machines. Freebuff requires human initiation
and active supervision under https://freebuff.com/terms-of-service.

Tests use simulated provider calls and temporary SQLite databases. They require no credentials.
