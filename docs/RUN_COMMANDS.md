# Run DEC on Windows with PowerShell

## Daily start

Open a PowerShell terminal in VS Code. For this checkout, run these two commands.

```powershell
Set-Location 'D:\GitHub\Data-Engineering-Copilot'
.\scripts\start.ps1
```

Leave this terminal open. Visit [DEC](http://127.0.0.1:8080) and sign in with your existing account. Local rules, document search and the synthetic evaluation work without an API key. If this is a new installation, follow [First-time setup](#first-time-setup) first.

In a second PowerShell terminal, check the server or open the browser.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8080/api/health'
Start-Process 'http://127.0.0.1:8080'
```

[API documentation](http://127.0.0.1:8080/docs) is available while the server runs. Press **Ctrl+C** in the server terminal to stop it. After changing configuration, stop and start DEC again.

All remaining commands assume the repository root. Choose only the sections you need.

## First-time setup

Install uv if needed. Restart PowerShell after installing it.

```powershell
winget install --id astral-sh.uv -e
```

Prepare the Python environment. This preserves an existing `.env`.

```powershell
Set-Location 'D:\GitHub\Data-Engineering-Copilot'
uv --version
uv python install 3.12
if (!(Test-Path .venv)) { uv venv --python 3.12 }
.\.venv\Scripts\python.exe --version
uv pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

For a fresh local demo database, create sample accounts and seed the Rebate Management workspace once. Store the generated passwords privately. Sign in as `demo_engineer` to access owner functions. Use `demo_reviewer` for independent review in the retail demo.

```powershell
uv run --no-sync python -m dec.cli demo
uv run --no-sync python -m dec.cli rebate demo_engineer --phase3
.\scripts\start.ps1
```

The `--phase3` option selects the enhanced sample workspace. Phase 5 evaluation uses its own temporary data and works with any workspace owner.

## Accounts and sample data

Use a trusted terminal. These commands change the database selected by your current configuration. To create your own account and sample workspace instead of using demo accounts, choose a new username in place of `analyst`.

```powershell
uv run --no-sync python -m dec.cli create-user analyst
uv run --no-sync python -m dec.cli rebate analyst
```

For an existing account, skip account creation. To reset a password, run the following command only when needed. It revokes the account's sessions.

```powershell
uv run --no-sync python -m dec.cli reset-password analyst
```

## Import a local folder

Use an account with write access. Find the project ID in the authenticated `GET /api/projects` response through [API documentation](http://127.0.0.1:8080/docs). Enter the folder path without surrounding quotes. The importer reads supported files directly inside that folder.

```powershell
$workspaceId = Read-Host 'Workspace ID'
$username = Read-Host 'DEC username'
$folder = Read-Host 'Absolute path to trusted folder'
uv run --no-sync python -m dec.cli ingest-folder --project $workspaceId --user $username --directory $folder --revision 2
```

Change the revision to match your files. For CLI help, run the following commands.

```powershell
uv run --no-sync python -m dec.cli --help
uv run --no-sync python -m dec.cli ingest-folder --help
```

## Optional live LLM and MCP

**Remote document transfer applies to every workspace served by the configured process.** Use only authorized data. For an isolated personal Groq demo, stop the normal server and use a fresh PowerShell terminal at the repository root. The following settings use a separate database and workspace folder. The API key is entered privately and stays in the process environment until cleared.

```powershell
$env:DEC_DATABASE = 'data/groq-demo.db'
$env:DEC_WORKSPACE_ROOT = 'workspaces/groq-demo'
$env:DEC_PROFILE = 'PERSONAL_DEMO'
$env:DEC_INLINE_WORKER = '1'
$env:DEC_LLM_PROVIDER = 'groq'
$env:DEC_DATABRICKS_SERVING = '0'
$env:DEC_LLM_MODEL = Read-Host 'Supported Groq model ID'
$env:DEC_LLM_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Groq API key' -AsSecureString)).Password
$env:DEC_ALLOW_REMOTE_DOCUMENTS = '1'
$env:DEC_MCP_ENABLED = '1'
$env:DEC_API_URL = 'http://127.0.0.1:8080'
```

For Groq defaults, verify that `DEC_LLM_BASE_URL` is blank in `.env` and no inherited base URL redirects requests. Keep API keys out of Git. On the **first run of this separate database** create its owner and sample data.

```powershell
uv run --no-sync python -m dec.cli create-user demo_owner
uv run --no-sync python -m dec.cli rebate demo_owner --phase3
```

Start the demo in the same terminal.

```powershell
.\scripts\start.ps1
```

Sign in as `demo_owner`. Under **Connections**, run **Test LLM connection** and **Test MCP connection**. Try AI-enhanced SQL Optimizer or ETL Test Generator. Check the report mode for fallback. Agentic investigation requires both probes to succeed.

After stopping with **Ctrl+C**, clear the key and close that terminal to discard the other session settings.

```powershell
Remove-Item Env:DEC_LLM_API_KEY -ErrorAction SilentlyContinue
```

For MCP alone, set `DEC_MCP_ENABLED=1` and keep `DEC_ALLOW_REMOTE_DOCUMENTS=0` in `.env`. Restart DEC and test through Connections. The browser manages the local capability. For an optional operator probe against the running local server, use a temporary signed-in session token in a second terminal.

```powershell
$env:DEC_API_URL = 'http://127.0.0.1:8080'
$env:DEC_MCP_TOKEN = [System.Net.NetworkCredential]::new('', (Read-Host 'Temporary DEC session token' -AsSecureString)).Password
try { uv run --no-sync python -m dec.mcp_client } finally { Remove-Item Env:DEC_MCP_TOKEN }
```

For enterprise endpoints, follow the [governance guide](SECURITY_AND_GOVERNANCE.md) and [README](../README.md). Do not apply the personal demo settings to enterprise data.

## Phase 5 evaluation

Run the offline benchmark without starting the server.

```powershell
uv run --no-sync python -m dec.evaluation.runner
```

To save a timestamped JSON report locally, use this alternative.

```powershell
New-Item -ItemType Directory -Force reports | Out-Null
$file = "reports/phase5-$(Get-Date -Format yyyyMMdd-HHmmss).json"
uv run --no-sync python -m dec.evaluation.runner | Set-Content -Encoding utf8 $file
if ($LASTEXITCODE -ne 0) { throw 'Evaluation failed' }
$result = Get-Content -Raw $file | ConvertFrom-Json
$result.thresholds
$result.failed
```

For saved workspace history, sign in as owner and select **Operations → AI Evaluation & Governance → Run synthetic evaluation**. The CLI and dashboard both use scripted AI responses even when a live model is configured. See [metric definitions](AI_EVALUATION_FRAMEWORK.md).

## Alternative startup and troubleshooting

If PowerShell blocks the startup script, run its Python command directly. Run only one server on port 8080.

```powershell
.\.venv\Scripts\python.exe -m uvicorn dec.api:app --host 127.0.0.1 --port 8080
```

To identify a process already listening on that port, run the following command. Stop your own previous server with **Ctrl+C** in its terminal.

```powershell
Get-NetTCPConnection -LocalPort 8080 -State Listen | Select-Object LocalAddress, OwningProcess
```

If jobs stay queued, check `DEC_INLINE_WORKER` in `.env`. The default value `1` runs jobs inside the API. With `0`, start a separate worker in another terminal at the same repository root with matching database, workspace and provider settings. Stop it with **Ctrl+C**.

```powershell
uv run --no-sync python -m dec.worker
```

## Optional Docker Compose deployment on localhost

Stop the local Python server first. With Docker Desktop running, set a private URL-safe `POSTGRES_PASSWORD` in the ignored `.env` file. Compose uses its own PostgreSQL database and volumes. Local SQLite accounts do not carry over.

```powershell
docker compose up --build -d
docker compose ps
docker compose logs --tail 50 api worker
```

Only on a fresh Compose database, initialize the sample accounts.

```powershell
docker compose exec api python -m dec.cli demo
docker compose exec api python -m dec.cli rebate demo_engineer --phase3
```

Open [DEC](http://127.0.0.1:8080). Stop the containers while retaining named volumes with the following command.

```powershell
docker compose down
```

## Developer checks

Install the development requirements once. Run the full suite or choose an individual test command. The live MCP test starts isolated local processes.

```powershell
uv pip install -r requirements-dev.txt
uv run --no-sync python -m unittest discover -s tests -v
uv run --no-sync python -m unittest tests.test_phase5 -v
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_live_stdio -v
```

For the browser smoke test, use the installed Chrome executable on this machine. Keep port 8765 free.

```powershell
$env:DEC_CHROMIUM_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
uv run --no-sync python -m tests.browser_smoke
```

