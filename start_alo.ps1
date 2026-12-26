$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    Start-Process 'http://localhost:8000'
    python -m uvicorn api.main:app --reload --port 8000
} finally {
    Pop-Location
}
