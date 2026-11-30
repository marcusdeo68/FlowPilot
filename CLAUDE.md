# FlowPilot — Claude Code entry point

Claude Code loads this file at session start. The shared agent rules live in
`AGENTS.md` and the engineering guardrails; they are imported below so Claude
Code and other agents follow the same instructions. Change the rules there, not
here.

@AGENTS.md
@docs/ENGINEERING_GUARDRAILS.md

## Claude Code specifics

- Guardrail roles map to project subagents in `.claude/agents/`: `planner`
  (read-only plan before code) and `independent-auditor` (fresh-context audit
  and full verification before sign-off). Use a fresh `general-purpose` agent
  as the debugger only when a failure recurs with an unclear cause.
- Resume from `docs/STATUS.md` (current checkpoint) and `docs/SESSION_HANDOFF.md`.
- Use `gh` for pull requests and CI evidence. Playwright MCP is available for
  interactive browser inspection; the pytest Chromium suite remains the
  verification of record.

## Local verification (mirrors `.github/workflows/ci.yml`)

Run from the repository root in PowerShell. The PostgreSQL test container is
`docker compose -f compose.test.yaml up -d --wait` (loopback port 5433,
database `flowpilot_test`); never point tests at `flowpilot_dev`.

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
npx.cmd --yes --package pyright@1.1.407 pyright
$env:FLOWPILOT_TEST_DATABASE_URL = 'postgresql+psycopg://flowpilot:synthetic-test-only@127.0.0.1:5433/flowpilot_test'
$env:FLOWPILOT_BROWSER_TESTS = '1'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.tools/playwright'
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m build
Get-ChildItem services/api/src/flowpilot_api/web/*.js | ForEach-Object { node --check $_.FullName }
node --test edge/worker.test.mjs
```

The hosted image rehearsal (`compose.hosted-test.yaml`) runs in CI; run it
locally when a change touches the container, migrations or hosted mode.
