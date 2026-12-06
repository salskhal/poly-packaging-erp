# One-time: create a separate, disposable database `poly_erp_demo` for screen recording, inside the
# running PostgreSQL container. It never touches poly_erp or poly_erp_test. Idempotent: does nothing
# if the database already exists. Run from the repository root with the `db` service healthy:
#     .\scripts\create-recording-db.ps1
$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot "..\.env"
function Get-DotEnvValue([string]$name) {
    $line = Get-Content $envFile | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { throw "$name is not set in .env" }
    return ($line -split "=", 2)[1].Trim().Trim('"')
}
$db = "poly_erp_demo"
$owner = Get-DotEnvValue "PP_OWNER_USER"
$app = Get-DotEnvValue "PP_APP_USER"
$super = Get-DotEnvValue "POSTGRES_SUPERUSER"
$exists = docker compose exec -T db psql -U $super -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'"
if ($exists -match "1") { Write-Host "$db already exists; nothing to do."; return }
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U $super -d postgres -c "CREATE DATABASE $db OWNER $owner ENCODING 'UTF8' TEMPLATE template0;"
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U $super -d $db -c "REVOKE ALL ON DATABASE $db FROM PUBLIC; GRANT CONNECT ON DATABASE $db TO $app; ALTER SCHEMA public OWNER TO $owner; REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT USAGE ON SCHEMA public TO $app; CREATE EXTENSION IF NOT EXISTS pgcrypto;"
Write-Host "Created $db. Next: . .\scripts\use-recording-db.ps1 ; then migrate and seed (see docs/demo-recording-plan.md)." -ForegroundColor Green
