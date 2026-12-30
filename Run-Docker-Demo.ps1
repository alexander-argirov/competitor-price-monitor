# Smoke-tests a separate Compose project. Never overwrites existing credentials.
$ErrorActionPreference = 'Stop'
$previousPort = $env:PRICE_MONITOR_PORT
$env:PRICE_MONITOR_PORT = '8001'
$composeArgs = @('compose','-p','price-monitor-smoke')
$baseUrl = 'http://127.0.0.1:8001'
Push-Location -LiteralPath $PSScriptRoot
try {
    $dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
    $docker = if ($dockerCommand) { $dockerCommand.Source } else { 'C:\Program Files\Docker\Docker\resources\bin\docker.exe' }
    if (-not (Test-Path -LiteralPath $docker)) { throw 'Docker executable not found.' }
    if (-not (Test-Path -LiteralPath '.env')) {
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), "POSTGRES_PASSWORD=$([Guid]::NewGuid().ToString('N'))`n", [Text.UTF8Encoding]::new($false))
    } elseif (Select-String -LiteralPath '.env' -SimpleMatch 'replace_with_your_own_local_password' -Quiet) {
        throw 'Replace the placeholder password in .env before continuing.'
    }
    & $docker @composeArgs up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose startup failed.' }
    $healthy = $false
    for ($i=0; $i -lt 30; $i++) {
        try { $h = Invoke-RestMethod "$baseUrl/health" -TimeoutSec 3; if ($h.status -eq 'ok') { $healthy = $true; break } } catch { Start-Sleep -Seconds 2 }
    }
    if (-not $healthy) { throw 'API health check failed. Run docker compose -p price-monitor-smoke logs api.' }
    & $docker @composeArgs exec -T api python monitor.py demo --use-configured-db
    if ($LASTEXITCODE -ne 0) { throw 'Demo import failed.' }
    & $docker @composeArgs exec -T api python monitor.py demo --use-configured-db
    if ($LASTEXITCODE -ne 0) { throw 'Repeated demo import failed.' }
    $changes = Invoke-RestMethod "$baseUrl/changes"
    if ($changes.total -ne 8) { throw 'Unexpected smoke report row count; check the dedicated smoke database.' }
    $history = Invoke-RestMethod "$baseUrl/history/byte-shop/B-100"
    if (@($history.items).Count -lt 2) { throw 'Price history missing.' }
    $comparison = Invoke-RestMethod "$baseUrl/compare?name=RTX%205060"
    if (@($comparison.items).Count -lt 2) { throw 'Product comparison missing.' }
    New-Item -ItemType Directory -Force -Path 'output' | Out-Null
    & $docker @composeArgs cp api:/app/output/price_changes.csv ./output/price_changes-postgres.csv
    if ($LASTEXITCODE -ne 0) { throw 'Report export copy failed.' }
    & $docker @composeArgs cp api:/app/output/price_report.xlsx ./output/price_report-postgres.xlsx
    if ($LASTEXITCODE -ne 0) { throw 'Excel report export copy failed.' }
    & $docker @composeArgs down
    if ($LASTEXITCODE -ne 0) { throw 'Smoke reports copied, but smoke stack teardown failed.' }
    Write-Host "Docker demo passed. Report rows: $($changes.total). Smoke stack stopped; volume retained. Main API untouched." -ForegroundColor Green
} finally {
    $env:PRICE_MONITOR_PORT = $previousPort
    Pop-Location
}
