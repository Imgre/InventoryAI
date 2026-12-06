param(
    [string]$LanIp,
    [switch]$Build
)

$ErrorActionPreference = 'Stop'
$previousBindIp = $env:INVENTORY_BIND_IP
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not $LanIp) {
        $wifi = Get-NetAdapter -Physical | Where-Object {
            $_.Status -eq 'Up' -and [int]$_.NdisPhysicalMedium -in 1, 9
        }
        $addresses = @($wifi | ForEach-Object {
            Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 |
                Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*' } |
                Select-Object -ExpandProperty IPAddress
        })
        if ($addresses.Count -ne 1) {
            throw 'Connect to the phone hotspot, or pass its laptop IPv4 address with -LanIp.'
        }
        $LanIp = $addresses[0]
    }

    $python = '.venv/Scripts/python.exe'
    if (-not (Test-Path $python)) { $python = 'python' }
    & $python -m infra.local_setup --lan-ip $LanIp
    if ($LASTEXITCODE -ne 0) { throw 'Local certificate setup failed.' }

    $env:INVENTORY_BIND_IP = $LanIp
    $compose = @('compose', '--env-file', '.local/.env', '-f', 'infra/compose.yaml')
    if ($Build) {
        docker @compose pull db photos
        if ($LASTEXITCODE -ne 0) { throw 'Compose image download failed.' }
        docker @compose --profile test build api web test
        if ($LASTEXITCODE -ne 0) { throw 'Compose build failed.' }
    }
    docker @compose up -d --no-build --pull never --wait db photos migrate api
    if ($LASTEXITCODE -ne 0) { throw 'Backend startup or migration failed.' }
    docker @compose run --rm --no-deps seed
    if ($LASTEXITCODE -ne 0) { throw 'Demo registry setup failed.' }
    docker @compose up -d --no-build --pull never --no-deps --force-recreate web
    if ($LASTEXITCODE -ne 0) { throw 'HTTPS proxy startup failed.' }

    $port = if ($env:INVENTORY_HTTPS_PORT) { $env:INVENTORY_HTTPS_PORT } else { '8443' }
    Write-Host "Open on the phone: https://${LanIp}:$port"
    Write-Host 'Install .local/lan-ca.crt on the phone once. Login: demo-inspector.'
    Write-Host 'Read DEMO_INSPECTOR_PASSWORD from the local .env file.'
} finally {
    $env:INVENTORY_BIND_IP = $previousBindIp
    Pop-Location
}
