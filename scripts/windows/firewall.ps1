#Requires -Version 5.0
<#
.SYNOPSIS
    LAN firewall helper for the Tabulation App on Windows servers.

.DESCRIPTION
    Mirrors scripts/firewall.sh (Linux/ufw): opens inbound TCP 2105 (or
    TABULATION_PORT) from the LOCAL SUBNET only, closes it again after the
    event, and reports what is currently open. Rules use Windows Firewall's
    built-in "LocalSubnet" address keyword, so they follow DHCP changes
    automatically, so there is no stale-subnet trap like the one the ufw script guards against.

    Idempotent: re-running `setup` when a correct rule exists is a no-op.
    `close` removes EVERY inbound allow rule for the port (post-event
    lockdown), not just the one we created.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File firewall.ps1 setup

.EXAMPLE
    ..\..\TabulationApp.bat         <- all-in-one launcher: opens the port at
                                       startup (one UAC prompt) when needed
    ..\..\TabulationApp.bat status  <- print OPEN/CLOSED for the port
    ..\..\TabulationApp.bat close   <- post-event lockdown (self-elevates)
#>
param(
    [ValidateSet("setup", "close", "status")]
    [string]$Mode = "status",
    [int]$Port = 0
)

if ($Port -le 0) {
    $Port = if ($env:TABULATION_PORT) { [int]$env:TABULATION_PORT } else { 2105 }
}
$RuleName = "Tabulation App (TCP $Port)"

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal $id).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-InboundAllowRules([int]$p) {
    Get-NetFirewallRule -Direction Inbound -Action Allow -ErrorAction SilentlyContinue |
        Where-Object { ($_ | Get-NetFirewallPortFilter).LocalPort -contains "$p" }
}

switch ($Mode) {
    "setup" {
        if (-not (Test-IsAdmin)) {
            Write-Host "ERROR: setup needs an elevated prompt." -ForegroundColor Red
            Write-Host "Run PowerShell as Administrator, or use TabulationApp.bat (it self-elevates)."
            exit 1
        }
        $existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
        if ($existing) {
            # Idempotent: verify the rule still covers LocalSubnet + TCP, else rebuild.
            $pf = $existing | Get-NetFirewallPortFilter
            $af = $existing | Get-NetFirewallAddressFilter
            $ok = ($pf.Protocol -eq "TCP") -and ($pf.LocalPort -eq "$Port") -and
                  ($af.RemoteAddress -contains "LocalSubnet")
            if ($ok) {
                Write-Host "OK: rule '$RuleName' already present (TCP $Port, LocalSubnet)." -ForegroundColor Green
                exit 0
            }
            Write-Host "Rebuilding stale rule '$RuleName'..." -ForegroundColor Yellow
            Remove-NetFirewallRule -DisplayName $RuleName
        }
        New-NetFirewallRule -DisplayName $RuleName `
            -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port `
            -RemoteAddress LocalSubnet -Profile Any | Out-Null
        Write-Host "OK: opened TCP $Port to the local subnet (rule '$RuleName')." -ForegroundColor Green
    }

    "close" {
        if (-not (Test-IsAdmin)) {
            Write-Host "ERROR: close needs an elevated prompt." -ForegroundColor Red
            exit 1
        }
        $rules = Get-InboundAllowRules $Port
        if (-not $rules) {
            Write-Host "OK: no inbound allow rules for TCP $Port; already closed." -ForegroundColor Green
            exit 0
        }
        $rules | Remove-NetFirewallRule
        Write-Host "Closed: removed $($rules.Count) inbound rule(s) for TCP $Port." -ForegroundColor Green
    }

    "status" {
        # Works without elevation (read-only query).
        $rules = Get-InboundAllowRules $Port
        if (-not $rules) {
            Write-Host "CLOSED: no inbound allow rules for TCP $Port on this machine." -ForegroundColor Yellow
            Write-Host "Judges on other devices cannot connect until you run:"
            Write-Host "  TabulationApp.bat          <- re-launch; it offers to open the port"
            Write-Host "  (or: firewall.ps1 setup, from an elevated PowerShell)"
            exit 0
        }
        foreach ($r in $rules) {
            $pf = $r | Get-NetFirewallPortFilter
            $af = $r | Get-NetFirewallAddressFilter
            Write-Host "OPEN: '$($r.DisplayName)': $($pf.Protocol)/$($pf.LocalPort)" -ForegroundColor Green
            Write-Host "      remote addresses: $($af.RemoteAddress -join ', ')"
        }
    }
}