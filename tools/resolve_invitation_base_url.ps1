param([ValidateRange(1,65535)][int]$FrontendPort = 5174)

# Read-only: never start Tailscale, change its ACLs or enable a public endpoint.
$ErrorActionPreference = 'Stop'
try {
    $command = Get-Command tailscale.exe -CommandType Application -ErrorAction SilentlyContinue
    $exe = if ($command) { $command.Source } else { Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { exit 0 }
    $json = & $exe status --json 2>$null
    if ($LASTEXITCODE -ne 0) { exit 0 }
    $status = ($json -join "`n") | ConvertFrom-Json
    if ($status.BackendState -ne 'Running' -or -not $status.Self) { exit 0 }
    $addresses = @($status.Self.TailscaleIPs | Where-Object {
        $ip = $null
        if ([System.Net.IPAddress]::TryParse([string]$_, [ref]$ip) -and $ip.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) {
            $bytes = $ip.GetAddressBytes()
            $bytes[0] -eq 100 -and $bytes[1] -ge 64 -and $bytes[1] -le 127
        }
    } | Select-Object -Unique)
    if ($addresses.Count -eq 1) {
        Write-Output ("http://{0}:{1}" -f $addresses[0], $FrontendPort)
    }
} catch {
    # Discovery is optional. The invitation UI fails closed without an origin.
    exit 0
}
