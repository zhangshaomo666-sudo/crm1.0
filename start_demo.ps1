param(
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$backendPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
$frontendRoot = Join-Path $projectRoot 'frontend'
$viteEntry = Join-Path $frontendRoot 'node_modules\vite\bin\vite.js'
$logRoot = Join-Path $projectRoot 'backend\logs'

function Ensure-CommandSucceeded([string]$Label) {
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit $LASTEXITCODE)." }
}

function Test-HttpEndpoint([string]$Url) {
    try {
        return (Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200
    } catch { return $false }
}

function Wait-HttpEndpoint([string]$Url) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (Test-HttpEndpoint $Url) { return }
        Start-Sleep -Milliseconds 400
    }
    throw "Service did not become ready: $Url. Check $logRoot"
}

Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $backendPython)) {
        & python -m venv (Join-Path $projectRoot '.venv')
        Ensure-CommandSucceeded 'Create Python virtual environment'
    }
    & $backendPython -c "import importlib.util,sys; sys.exit(0 if all(importlib.util.find_spec(name) for name in ['fastapi','sqlalchemy','mcp','uvicorn','pydantic_settings','pytest','httpx']) else 1)"
    if ($LASTEXITCODE -ne 0) {
        & $backendPython -m pip install -r (Join-Path $projectRoot 'backend\requirements.txt')
        Ensure-CommandSucceeded 'Install backend dependencies'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'backend\.env'))) {
        Copy-Item -LiteralPath (Join-Path $projectRoot 'backend\.env.example') -Destination (Join-Path $projectRoot 'backend\.env')
    }
    if (-not (Test-Path -LiteralPath (Join-Path $frontendRoot '.env'))) {
        Copy-Item -LiteralPath (Join-Path $frontendRoot '.env.example') -Destination (Join-Path $frontendRoot '.env')
    }
    Push-Location $frontendRoot
    try {
        & node -e "for(const name of ['vue','vite','echarts','@vitejs/plugin-vue']) {try{require.resolve(name)}catch(e){process.exit(1)}}"
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $viteEntry)) {
            & npm ci
            Ensure-CommandSucceeded 'Install frontend dependencies'
        }
    } finally { Pop-Location }
    New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

    $backendListener = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
    if ($backendListener.Count -gt 0) {
        $processId = $backendListener[0].OwningProcess
        Write-Host "Port 8000 is occupied by PID $processId. Checking CRM health..."
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3
        if ($health.status -ne 'ok' -or $null -eq $health.counts.customers) {
            throw 'Port 8000 is not a healthy CRM backend. Stop the conflicting service before retrying.'
        }
        if (-not ($backendListener.LocalAddress -contains '0.0.0.0' -or $backendListener.LocalAddress -contains '::')) {
            throw 'The running backend only listens locally. Stop it and rerun this script to bind 0.0.0.0:8000.'
        }
        Write-Host 'Reusing the healthy CRM backend; no process was stopped.'
    } else {
        & $backendPython -m backend.seed_data
        Ensure-CommandSucceeded 'Initialize demo data (existing records are preserved)'
        $previousHost = $env:HOST
        $previousPort = $env:PORT
        try {
            $env:HOST = '0.0.0.0'; $env:PORT = '8000'
            $backend = Start-Process -FilePath $backendPython -ArgumentList '-m', 'backend' -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logRoot 'server.stdout.log') -RedirectStandardError (Join-Path $logRoot 'server.stderr.log') -PassThru
            Write-Host "Started FastAPI on 0.0.0.0:8000 (launcher PID $($backend.Id))."
        } finally { $env:HOST = $previousHost; $env:PORT = $previousPort }
        Wait-HttpEndpoint 'http://127.0.0.1:8000/api/health'
    }

    $frontListener = @(Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue)
    if ($frontListener.Count -gt 0) {
        $processId = $frontListener[0].OwningProcess
        $page = Invoke-WebRequest -Uri 'http://127.0.0.1:5173' -UseBasicParsing -TimeoutSec 3
        if ($page.Content -notmatch 'src/main.js|TsingWin') {
            throw "Port 5173 is occupied by a different service (PID $processId)."
        }
        Write-Host "Reusing the frontend on port 5173 (PID $processId)."
    } else {
        # Launch the same Vite entry used by npm run dev, without opening a console window.
        $node = (Get-Command node -ErrorAction Stop).Source
        $vite = Start-Process -FilePath $node -ArgumentList 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5173' -WorkingDirectory $frontendRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logRoot 'frontend.stdout.log') -RedirectStandardError (Join-Path $logRoot 'frontend.stderr.log') -PassThru
        Write-Host "Started Vue/Vite (npm run dev, PID $($vite.Id))."
        Wait-HttpEndpoint 'http://127.0.0.1:5173'
    }
    Write-Host 'Frontend: http://127.0.0.1:5173'
    Write-Host 'API docs: http://127.0.0.1:8000/docs'
    Write-Host 'Health:   http://127.0.0.1:8000/api/health'
    if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:5173' }
} finally { Pop-Location }
