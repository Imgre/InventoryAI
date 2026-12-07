param(
    [string]$LanIp,
    [switch]$Build,
    [switch]$HttpTest
)

$ErrorActionPreference = 'Stop'
$previousBindIp = $env:INVENTORY_BIND_IP
$previousJwtPem = $env:INVENTORY_JWT_PEM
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
    $setupArgs = @('-m', 'infra.local_setup', '--lan-ip', $LanIp)
    if ($HttpTest) { $setupArgs += '--http-test' }
    & $python @setupArgs
    if ($LASTEXITCODE -ne 0) { throw 'Local setup failed.' }

    $env:INVENTORY_BIND_IP = $LanIp
    $env:INVENTORY_JWT_PEM = Get-Content -LiteralPath '.local/jwt.pem' -Raw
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
    $frontend = if ($HttpTest) { 'web-http-test' } else { 'web' }
    docker @compose up -d --no-build --pull never --no-deps --force-recreate $frontend
    if ($LASTEXITCODE -ne 0) { throw 'Web proxy startup failed.' }

    if ($HttpTest) {
        $port = if ($env:INVENTORY_HTTP_TEST_PORT) { $env:INVENTORY_HTTP_TEST_PORT } else { '18080' }
        Write-Host "Open on the phone: http://${LanIp}:$port"
        Write-Host "Admin: http://${LanIp}:$port/admin"
        if ($LanIp -ne '127.0.0.1') {
            Write-Host 'Enable this HTTP origin in Chrome: chrome://flags/#unsafely-treat-insecure-origin-as-secure'
        }
    } else {
        $port = if ($env:INVENTORY_HTTPS_PORT) { $env:INVENTORY_HTTPS_PORT } else { '8443' }
        Write-Host "Open on the phone: https://${LanIp}:$port"
        Write-Host 'Install .local/lan-ca.crt on the phone once.'
    }
    Write-Host 'Login: demo-inspector. Read DEMO_INSPECTOR_PASSWORD from the local .env file.'
} finally {
    $env:INVENTORY_BIND_IP = $previousBindIp
    $env:INVENTORY_JWT_PEM = $previousJwtPem
    Pop-Location
}
