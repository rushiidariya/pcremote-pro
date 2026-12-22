# Run once as Administrator to allow PCRemote Pro port 8765 on Private Wi-Fi networks
New-NetFirewallRule `
    -DisplayName "PCRemote Pro Receiver (TCP 8765)" `
    -Direction Inbound `
    -Protocol TCP `
    -LocalPort 8765 `
    -Profile Private `
    -Action Allow
Write-Host "Firewall rule added for TCP port 8765 (Private networks)." -ForegroundColor Green
