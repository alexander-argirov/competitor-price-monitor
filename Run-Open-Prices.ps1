param([switch]$Live, [switch]$DashboardOnly)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Live -and $DashboardOnly) { throw 'Choose Live or DashboardOnly, not both.' }
    if (-not (Test-Path -LiteralPath '.env')) { throw 'Create .env from .env.example and set the local PostgreSQL password first.' }
    if ($Live) {
        Write-Host 'Open Prices requests a contact email in the User-Agent. No account or API key is needed.'
        Write-Host 'The email is sent to Open Prices with each request and is not saved by this script.'
        $contact = Read-Host 'Contact email (or Ctrl+C to cancel)'
        if ($contact -notmatch '^[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+$' -or $contact -match '[^!-~]') {
            throw 'Invalid contact email.'
        }
    }
    docker compose up -d --build api
    if ($LASTEXITCODE -ne 0) { throw 'Docker build/start failed.' }
    if ($DashboardOnly) {
        # Existing observations and reports are untouched; no external request.
        Write-Host 'Rebuilt dashboard against existing saved observations.'
    } elseif ($Live) {
        docker compose exec -T -e "OPEN_PRICES_CONTACT=$contact" api python -B open_prices.py collect --use-configured-db
    } else {
        docker compose exec -T api python -B open_prices.py sample
    }
    if (-not $DashboardOnly) {
        if ($LASTEXITCODE -ne 0) { throw 'Open Prices import or report generation failed; check the error before using reports.' }
        $folder = if ($Live) { 'output\open-prices-docker' } else { 'output\open-prices-sample-docker' }
        $remote = if ($Live) { 'open-prices' } else { 'open-prices-sample' }
        New-Item -ItemType Directory -Force -Path $folder | Out-Null
        foreach ($file in @('observations.csv','latest_observations.csv','rejected_observations.csv','open_prices.xlsx','SOURCE.txt')) {
            docker compose cp "api:/app/output/$remote/$file" (Join-Path $folder $file)
            if ($LASTEXITCODE -ne 0) { throw "Copy failed: $file" }
        }
    }
    $binding = docker compose port api 8000
    if ($LASTEXITCODE -ne 0 -or $binding -notmatch '^127\.0\.0\.1:(\d+)$') { throw 'Unexpected API port binding.' }
    $port = $Matches[1]
    $url = "http://127.0.0.1:$port/open-prices/observations"
    $response = $null
    for ($i=0; $i -lt 12; $i++) {
        try { $response = Invoke-RestMethod -Uri $url -TimeoutSec 5; break }
        catch { Start-Sleep -Seconds 2 }
    }
    if ($null -eq $response -or @($response.items | Where-Object { $_.stock_status -ne 'unknown' }).Count -ne 0) {
        throw 'Open Prices API smoke test failed.'
    }
    foreach ($path in @('dashboard','dashboard-assets/app.js','dashboard-assets/chart-data.js','dashboard-assets/style.css')) {
        $check = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/$path" -TimeoutSec 10
        if ($check.StatusCode -ne 200 -or -not $check.Content) { throw "Dashboard asset failed: $path" }
    }
    if ($response.total -eq 0) { Write-Warning 'API responded but no live observations are saved.' }
    else { Write-Host "Open Prices API passed: $($response.total) saved observations. $url" -ForegroundColor Green }
    Write-Host "Dashboard: http://127.0.0.1:$port/dashboard"
    if (-not $DashboardOnly) { Write-Host "Reports: $folder" }
} finally {
    Remove-Variable contact -ErrorAction SilentlyContinue
    Pop-Location
}
