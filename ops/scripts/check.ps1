<#
  Runs the same checks as CI, in one go, and tells you which ones failed.

    .\ops\scripts\check.ps1            Python side: ruff, mypy, pytest, OpenAPI contract
    .\ops\scripts\check.ps1 -Web       also type-check and build the web app (needs Node 22 and pnpm)
    .\ops\scripts\check.ps1 -SkipTests only the quick static checks

  One-time setup:   pip install -e ".[dev]"      (and copy config/.env.example to config/.env)
  The API tests need the stack's database:  docker compose -f config/compose.yaml up -d postgres redis
  (tests that need it skip themselves when it is not reachable).

  This script only reads and tests. It changes no files.
#>
[CmdletBinding()]
param(
  [switch]$Web,
  [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$script:failed = @()

function Invoke-Step([string]$Name, [scriptblock]$Command) {
  Write-Host ""
  Write-Host "== $Name" -ForegroundColor Cyan
  $global:LASTEXITCODE = 0
  try {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "exit code $LASTEXITCODE" }
    Write-Host "   ok" -ForegroundColor Green
  } catch {
    $script:failed += $Name
    Write-Host "   FAILED: $($_.Exception.Message)" -ForegroundColor Red
  }
}

Invoke-Step "ruff (lint)" { ruff check . }
Invoke-Step "mypy (types)" { mypy backend rag agentic }
Invoke-Step "OpenAPI contract is up to date" { python ops/scripts/export_openapi.py --check }
if (-not $SkipTests) {
  Invoke-Step "pytest" { pytest -q }
}
if ($Web) {
  Push-Location "ui"
  try {
    Invoke-Step "web: type check" { pnpm typecheck }
    Invoke-Step "web: build" { pnpm build }
  } finally {
    Pop-Location
  }
}

Write-Host ""
if ($script:failed.Count -eq 0) {
  Write-Host "All checks passed." -ForegroundColor Green
} else {
  Write-Host ("Failed: " + ($script:failed -join ", ")) -ForegroundColor Red
  exit 1
}
