<#
  One script to run MindNest AI. Run it from any folder:

    .\ops\scripts\run.ps1 up          Build and start the whole stack in Docker (web, API, worker, database, mail catcher)
    .\ops\scripts\run.ps1 web         Work on the web app: stops the Docker web container and runs it live on this PC, so every save shows at once
    .\ops\scripts\run.ps1 models      Start the model service on this PC (needs the conda env; add -Fake for placeholder vectors)
    .\ops\scripts\run.ps1 status      What is running
    .\ops\scripts\run.ps1 logs api    Follow the log of one service (api, worker, web, ...); no name = all
    .\ops\scripts\run.ps1 restart api Restart one service (or all)
    .\ops\scripts\run.ps1 down        Stop the stack (your data is kept)
    .\ops\scripts\run.ps1 migrate     Apply database migrations inside Docker
    .\ops\scripts\run.ps1 admin grant you@example.com     Also: revoke, list
    .\ops\scripts\run.ps1 test        Start the database, migrate, run the whole test suite (extra pytest arguments are passed on)
    .\ops\scripts\run.ps1 check       Lint, types, tests and the API contract (add -Web for the web app)
    .\ops\scripts\run.ps1 eval -Mode Offline              The evaluation runner (see ops\scripts\run-evals.ps1)

  Settings: copy config\.env.example to config\.env only if you want to change something; the stack starts without it.
#>
param(
  [ValidateSet("up", "down", "restart", "logs", "status", "web", "models", "test", "check", "migrate", "admin", "eval", "help")]
  [string]$Command = "help"
)

# Everything after the command (service names, -Fake, -Mode Offline, pytest arguments, ...) is passed on as typed.
$Rest = @($args)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

function Show-Help {
  foreach ($line in (Get-Content $PSCommandPath | Select-Object -Skip 1)) {
    if ($line.Trim() -eq "#>") { break }
    Write-Host ($line -replace '^  ', '')
  }
}

# docker compose with the project's compose file; stops this script when a command fails.
function Invoke-Compose {
  docker compose -f config/compose.yaml @args
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# Another script of this folder, in a fresh PowerShell so that its switches (-Fake, -Web, -Mode Offline) pass through as typed.
function Invoke-Script([string]$Name) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot $Name) @Rest
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Command) {
  "up" {
    Invoke-Compose up -d --build @Rest
    Write-Host ""
    Write-Host "Web app    http://localhost:3000" -ForegroundColor Green
    Write-Host "API docs   http://localhost:8000/api/docs"
    Write-Host "Mailpit    http://localhost:8025   (emails the app sends, such as the sign-up confirmation)"
    Write-Host ""
    Write-Host "Documents are read by the model service. Start it in another window:  .\ops\scripts\run.ps1 models"
  }
  "down"    { Invoke-Compose down @Rest }
  "restart" { Invoke-Compose restart @Rest }
  "status"  { Invoke-Compose ps @Rest }
  "logs"    { Invoke-Compose logs -f --tail 100 @Rest }
  "migrate" { Invoke-Compose run --rm migrate }
  "admin" {
    if ($Rest.Count -eq 0) { throw "Usage: run.ps1 admin grant|revoke|list [email]" }
    Invoke-Compose run --rm migrate python -m backend.main admin @Rest
  }
  "web" {
    # The Docker web image is a finished build, so a UI edit would need a rebuild. This runs the same app with hot reload instead:
    # it frees port 3000 and starts `pnpm dev`, talking to the API that Docker already exposes on port 8000.
    $ErrorActionPreference = "Continue"
    docker compose -f config/compose.yaml stop web *> $null
    Set-Location ui
    # node_modules can be present but broken (an install that was cut short); check for Next itself, and reinstall when it is missing.
    if (-not (Test-Path "node_modules/next/package.json")) {
      Write-Host "Installing the web app's packages (a few minutes the first time)..." -ForegroundColor Yellow
      if (Test-Path "node_modules") { Remove-Item "node_modules" -Recurse -Force }
      pnpm install
      if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $env:API_INTERNAL_URL = "http://localhost:8000"
    Write-Host "Web app (live)  http://localhost:3000   - saves show at once; Ctrl+C to stop." -ForegroundColor Green
    Write-Host "Back to the Docker version later:  .\ops\scripts\run.ps1 up" -ForegroundColor DarkGray
    pnpm dev
  }
  "models" {
    if ($Rest -contains "-Fake") { & (Join-Path $PSScriptRoot "start-models.ps1") -Fake }
    else { & (Join-Path $PSScriptRoot "start-models.ps1") }
  }
  "test" {
    if (-not (Test-Path "config/.env")) {
      Copy-Item "config/.env.example" "config/.env"
      Write-Host "Created config/.env from config/.env.example (development defaults)." -ForegroundColor Yellow
    }
    Invoke-Compose up -d --wait postgres redis
    alembic -c config/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    python -m pytest -q @Rest
    exit $LASTEXITCODE
  }
  "check" { Invoke-Script "check.ps1" }
  "eval"  { Invoke-Script "run-evals.ps1" }
  default { Show-Help }
}
