param([ValidateRange(1,65535)][int]$FrontendPort = 5174)

# Read-only: discover ONLY a previously configured private HTTPS Tailscale Serve.
# Do not configure Serve, enable Funnel, open a firewall, or guess from a tailnet IP.
$ErrorActionPreference = 'Stop'
try {
    $command = Get-Command tailscale.exe -CommandType Application -ErrorAction SilentlyContinue
    $exe = if ($command) { $command.Source } else { Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { exit 0 }

    $statusJson = & $exe status --json 2>$null
    if ($LASTEXITCODE -ne 0) { exit 0 }
    $status = ($statusJson -join [Environment]::NewLine) | ConvertFrom-Json
    if ($status.BackendState -ne 'Running' -or -not $status.Self) { exit 0 }
    $dnsName = ([string]$status.Self.DNSName).Trim().TrimEnd('.').ToLowerInvariant()
    if ($dnsName -notmatch '^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net$') { exit 0 }

    $serveJson = & $exe serve status --json 2>$null
    if ($LASTEXITCODE -ne 0) { exit 0 }
    $serve = ($serveJson -join [Environment]::NewLine) | ConvertFrom-Json
    $tcp443 = $serve.TCP.PSObject.Properties['443']
    if (-not $tcp443 -or $tcp443.Value.HTTPS -ne $true) { exit 0 }

    $site = '{0}:443' -f $dnsName
    $web = $serve.Web.PSObject.Properties[$site]
    if (-not $web) { exit 0 }
    $rootHandler = $web.Value.Handlers.PSObject.Properties['/']
    if (-not $rootHandler) { exit 0 }
    $proxyUri = $null
    if (-not [System.Uri]::TryCreate([string]$rootHandler.Value.Proxy, [System.UriKind]::Absolute, [ref]$proxyUri)) { exit 0 }
    if ($proxyUri.Scheme -ne 'http' -or $proxyUri.Host -notin @('127.0.0.1', 'localhost', '::1', '[::1]') -or
        $proxyUri.Port -ne $FrontendPort -or $proxyUri.AbsolutePath -ne '/' -or
        $proxyUri.Query -or $proxyUri.Fragment -or $proxyUri.UserInfo) { exit 0 }

    # Funnel is publicly reachable; only a private tailnet Serve may be auto-discovered.
    # Tailscale omits AllowFunnel entirely when no public routes are enabled.
    # An absent/null map is private, not an exception. Reject malformed or
    # enabled entries rather than letting an unexpected value bypass the guard.
    $funnelMap = $serve.PSObject.Properties['AllowFunnel']
    if ($funnelMap -and $null -ne $funnelMap.Value) {
        $funnel = $serve.AllowFunnel.PSObject.Properties[$site]
        if ($funnel -and ($funnel.Value -isnot [bool] -or $funnel.Value)) { exit 0 }
    }
    Write-Output ('https://{0}' -f $dnsName)
} catch {
    # Never advertise an unverified invitation origin.
    exit 0
}
