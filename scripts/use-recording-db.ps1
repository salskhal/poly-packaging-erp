# Point THIS PowerShell session at the disposable recording database (poly_erp_demo).
# Dot-source it from the repository root in each terminal that runs the recording API/web:
#     . .\scripts\use-recording-db.ps1
# Process environment variables only; they override .env for this session. The recording API listens on
# 8002 and the recording web app on 3002, so it can never be confused with 8000/3000 (primary) or
# 8001/3001 (rehearsal). poly_erp and poly_erp_test are never touched.
$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot "..\.env"
if (-not (Test-Path $envFile)) { throw "No .env found at $envFile (copy .env.example first)." }
function Get-DotEnvValue([string]$name) {
    $line = Get-Content $envFile | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { throw "$name is not set in .env" }
    return ($line -split "=", 2)[1].Trim().Trim('"')
}
# Derive the demo URLs from the primary URLs by swapping only the database name.
$runtime = (Get-DotEnvValue "DATABASE_URL") -replace "/poly_erp(\?|$)", '/poly_erp_demo$1'
$owner = (Get-DotEnvValue "MIGRATION_DATABASE_URL") -replace "/poly_erp(\?|$)", '/poly_erp_demo$1'
foreach ($url in @($runtime, $owner)) {
    if ($url -notmatch "/poly_erp_demo(\?|$)") { throw "Refusing: recording URLs must target poly_erp_demo." }
}
$env:DATABASE_URL = $runtime
$env:MIGRATION_DATABASE_URL = $owner
$env:ALLOWED_ORIGINS = "http://localhost:3002,http://127.0.0.1:3002"
$env:API_INTERNAL_URL = "http://127.0.0.1:8002"
Write-Host "Recording mode: database poly_erp_demo, API port 8002, web port 3002." -ForegroundColor Yellow
