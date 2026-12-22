$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    & .\.venv\Scripts\python.exe -m uvicorn dec.api:app --host 127.0.0.1 --port 8080
} finally {
    Pop-Location
}
