# Point THIS PowerShell session at the disposable rehearsal database (poly_erp_test).
#
# Dot-source it from the repository root, in each terminal that runs the API or seed:
#     . .\scripts\use-rehearsal-db.ps1
#
# It sets process environment variables only (they override .env for this session and
# vanish when the terminal closes). The primary demonstration database poly_erp is never
# touched. The rehearsal API listens on 8001 and the rehearsal web app on 3001, so they can
# never be confused with the normal 8000/3000 instance.
#
# NOTE: the backend test suite (uv run pytest) also uses poly_erp_test and wipes it. Do not
# run the tests while a rehearsal is in progress.

$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot "..\.env"
if (-not (Test-Path $envFile)) { throw "No .env found at $envFile (copy .env.example first)." }

function Get-DotEnvValue([string]$name) {
    $line = Get-Content $envFile | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { throw "$name is not set in .env" }
    return ($line -split "=", 2)[1].Trim().Trim('"')
}

$runtime = Get-DotEnvValue "TEST_DATABASE_URL"
$owner = Get-DotEnvValue "TEST_MIGRATION_DATABASE_URL"
foreach ($url in @($runtime, $owner)) {
    if ($url -notmatch "/poly_erp_test(\?|$)") {
        throw "Refusing: rehearsal URLs must target poly_erp_test (got a different database)."
    }
}

$env:DATABASE_URL = $runtime
$env:MIGRATION_DATABASE_URL = $owner
$env:ALLOWED_ORIGINS = "http://localhost:3001,http://127.0.0.1:3001"
$env:API_INTERNAL_URL = "http://127.0.0.1:8001"
Write-Host "Rehearsal mode: database poly_erp_test, API port 8001, web port 3001." -ForegroundColor Yellow
