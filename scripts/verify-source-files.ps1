# Verifies the original assessment files are present and unmodified (SHA-256).
# Windows PowerShell 5.1 compatible. Usage:  .\scripts\verify-source-files.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$expected = @{
  'requirements\Poly_Packaging_Sample_Dataset.xlsx' = '450CCD1EE206606BDAE983ABCF32EB8D3EF4C0B7B9D7CC1590EC1EB42AA7DA0D'
  'requirements\Khalid_test.pdf'                    = '82B908E34D715BB42015845CBCFD44B0F51719FC23F2A0B64DC28DB33B350EE5'
}
$failed = $false
foreach ($rel in $expected.Keys) {
  $path = Join-Path $root $rel
  if (-not (Test-Path $path)) { Write-Host "MISSING  $rel"; $failed = $true; continue }
  $hash = (Get-FileHash -Algorithm SHA256 -Path $path).Hash
  if ($hash -eq $expected[$rel]) { Write-Host "OK       $rel" }
  else { Write-Host "CHANGED  $rel ($hash)"; $failed = $true }
}
if ($failed) { exit 1 }
