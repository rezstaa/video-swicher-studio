$ErrorActionPreference = 'Continue'
Write-Host "=== Perbaikan Jaringan & Windows Firewall untuk NDI (Video Switcher <-> EasyWorship 7) ===" -ForegroundColor Cyan

# 1. Ubah profil jaringan Ethernet aktif dari Public ke Private
Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' } | ForEach-Object {
    Write-Host ("Mengubah profil jaringan '" + $_.InterfaceAlias + "' ke Private...") -ForegroundColor Yellow
    Set-NetConnectionProfile -InterfaceIndex $_.InterfaceIndex -NetworkCategory Private
}

# 2. Ubah rule Windows Firewall yang memblokir Inbound F:\EasyWorship 7\EasyWorship.exe menjadi Allow
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like '*F:\EasyWorship 7\*' } | ForEach-Object {
    $rule = Get-NetFirewallRule -AssociatedNetFirewallApplicationFilter $_
    if ($rule.Direction -eq 'Inbound' -and $rule.Action -eq 'Block') {
        Write-Host ("Membuka blokir Inbound Firewall: " + $rule.DisplayName + " (" + $_.Program + ", " + $rule.Profile + ")") -ForegroundColor Yellow
        Set-NetFirewallRule -Name $rule.Name -Action Allow -Enabled True
    }
}

# 3. Pastikan EasyWorship, EasyWorshipHelper, Video Switcher.exe, dan .venv python.exe memiliki aturan Allow Inbound (Private & Public)
$apps = @(
    @{ Name = 'EasyWorship 7 (NDI Allow)'; Program = 'F:\EasyWorship 7\EasyWorship.exe' },
    @{ Name = 'EasyWorship 7 Helper (NDI Allow)'; Program = 'F:\EasyWorship 7\EasyWorshipHelper.exe' },
    @{ Name = 'Video Switcher EXE (NDI Allow)'; Program = 'C:\Users\Admin\.gemini\antigravity\scratch\video-switcher\Video Switcher.exe' },
    @{ Name = 'Video Switcher Python venv (NDI Allow)'; Program = 'C:\Users\Admin\.gemini\antigravity\scratch\video-switcher\.venv\Scripts\python.exe' }
)

foreach ($app in $apps) {
    if (Test-Path $app.Program) {
        foreach ($proto in @('TCP', 'UDP')) {
            $ruleName = "$($app.Name) - $proto"
            $existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
            if ($existing) {
                Set-NetFirewallRule -DisplayName $ruleName -Action Allow -Enabled True -Profile Private,Public
            } else {
                New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Program $app.Program -Protocol $proto -Action Allow -Profile Private,Public -Enabled True | Out-Null
            }
        }
        Write-Host ("Aturan Allow Inbound aktif: " + $app.Program) -ForegroundColor Green
    }
}

Write-Host "`nSelesai! Silakan restart EasyWorship 7, lalu cek tab Media -> Feeds -> '+' -> NDI." -ForegroundColor Cyan
Start-Sleep -Seconds 3
