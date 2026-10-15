param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
try {
    $basisRoot = $PSScriptRoot
    $tailscaleExe = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
    $pythonExe = Join-Path $basisRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $tailscaleExe)) { throw 'Install Tailscale and sign in first: https://tailscale.com/download' }
    if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'The bot Python environment is missing. Set up .venv before using this launcher.' }
    $tailState = (& $tailscaleExe status --json | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $tailState.BackendState -ne 'Running') { throw 'Open Tailscale, sign in, and connect before starting Basis.' }
    $basisDns = $tailState.Self.DNSName.TrimEnd('.')
    $basisOwner = $tailState.User.PSObject.Properties[[string]$tailState.Self.UserID].Value.LoginName
    if (-not $basisOwner -or $basisDns -notmatch '^[a-z0-9-]+\.[a-z0-9-]+\.ts\.net$') { throw 'Tailscale must have a signed-in account and a MagicDNS hostname.' }
    $basisOrigin = 'https://' + $basisDns
    $serveState = (& $tailscaleExe serve status --json | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Could not read Tailscale Serve settings.' }
    if ($serveState.AllowFunnel -and @($serveState.AllowFunnel.PSObject.Properties | Where-Object { $_.Value -eq $true }).Count) {
        throw 'Public Funnel is enabled. Disable it before using the private bot launcher.'
    }
    $serveWeb = $null
    $serveTcp = $null
    if ($serveState.Web) { $serveWeb = $serveState.Web.PSObject.Properties[$basisDns + ':443'] }
    if ($serveState.TCP) { $serveTcp = $serveState.TCP.PSObject.Properties['443'] }
    if (($serveWeb -and $serveWeb.Value.Handlers.'/'.Proxy -ne 'http://127.0.0.1:8765') -or
        ($serveTcp -and -not $serveTcp.Value.HTTPS)) {
        throw 'Port 443 already serves something else. Its settings have been left unchanged.'
    }
    $basisRuntime = Join-Path $basisRoot 'runtime'
    New-Item -ItemType Directory -Path $basisRuntime -Force | Out-Null
    $basisAccess = Join-Path $basisRuntime 'remote-access.json'
    if (Test-Path -LiteralPath $basisAccess) {
        $savedAccess = Get-Content -LiteralPath $basisAccess -Raw | ConvertFrom-Json
        if ($savedAccess.origin -cne $basisOrigin -or $savedAccess.owner_login -cne $basisOwner) {
            throw 'The Tailscale account or hostname changed. Review runtime\remote-access.json before switching access.'
        }
    } else {
        @{ origin = $basisOrigin; owner_login = $basisOwner } | ConvertTo-Json | Set-Content -LiteralPath $basisAccess -Encoding UTF8
    }
    $basisLocal = 'http://127.0.0.1:8765'
    $basisReady = $false
    try {
        $health = Invoke-RestMethod ($basisLocal + '/api/status?mode=demo') -TimeoutSec 3
        $basisReady = [bool]$health.config.symbol
    } catch { }
    if (-not $basisReady) {
        $dashboardArg = '"' + (Join-Path $basisRoot 'dashboard.py') + '"'
        $basisProcess = Start-Process -FilePath $pythonExe -ArgumentList @($dashboardArg, '--no-browser') -WorkingDirectory $basisRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $basisRuntime 'dashboard-output.log') -RedirectStandardError (Join-Path $basisRuntime 'dashboard-errors.log')
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            if ($basisProcess.HasExited) { throw 'The dashboard could not start. See runtime\dashboard-errors.log.' }
            try {
                $health = Invoke-RestMethod ($basisLocal + '/api/status?mode=demo') -TimeoutSec 1
                $basisReady = [bool]$health.config.symbol
                if ($basisReady) { break }
            } catch { }
            Start-Sleep -Milliseconds 300
        }
        if (-not $basisReady) { throw 'The dashboard did not become ready. See runtime\dashboard-errors.log.' }
    }
    # This tests the private account check without starting or changing trading.
    try {
        Invoke-RestMethod ($basisLocal + '/api/session') -Headers @{ Host = $basisDns; 'Tailscale-User-Login' = $basisOwner } -TimeoutSec 3 | Out-Null
    } catch {
        throw 'The open dashboard has not loaded private access. Stop its engine, close its dashboard window, then run this launcher again.'
    }
    & $tailscaleExe serve --bg --https=443 http://127.0.0.1:8765
    if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serve setup did not finish. Follow the Tailscale message above and run this launcher again.' }
    Write-Host ('Private dashboard: ' + $basisOrigin)
    Write-Host 'On your other devices, connect Tailscale with the same account and open this address.'
    Write-Host 'Trading starts only when you press Start engine. Keep this PC awake and online.'
    if (-not $NoBrowser) { Start-Process $basisLocal }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
