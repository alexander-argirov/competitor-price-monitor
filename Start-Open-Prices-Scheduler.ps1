$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$previous = $env:OPEN_PRICES_CONTACT
try {
    if (-not (Test-Path -LiteralPath '.env')) { throw 'Configure local PostgreSQL .env first.' }
    Write-Host 'One collection attempt per UTC day at/after 08:00 UTC, while Docker is running.'
    Write-Host 'The contact email is sent to Open Prices and is visible in the scheduler container configuration.'
    Write-Host 'It is not written to a project file by this script.'
    $contact = Read-Host 'Contact email (or Ctrl+C to cancel)'
    if ($contact -notmatch '^[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+$' -or $contact -match '[^!-~]') { throw 'Invalid contact email.' }
    $env:OPEN_PRICES_CONTACT = $contact
    docker compose --profile schedule-open-prices up -d --build api open-prices-scheduler
    if ($LASTEXITCODE -ne 0) { throw 'Could not start scheduler.' }
    Write-Host 'Scheduler requested. Inspect: docker compose logs open-prices-scheduler'
} finally {
    if ($null -eq $previous) { Remove-Item Env:OPEN_PRICES_CONTACT -ErrorAction SilentlyContinue }
    else { $env:OPEN_PRICES_CONTACT = $previous }
    Remove-Variable contact,previous -ErrorAction SilentlyContinue
    Pop-Location
}
