# Run once as Administrator to allow R Control ports 8765 (app) and 2222 (SSH, only used when enabled) on Private Wi-Fi networks
New-NetFirewallRule `
    -DisplayName "PCRemote Pro Receiver (TCP 8765)" `
    -Direction Inbound `
    -Protocol TCP `
    -LocalPort 8765 `
    -Profile Private `
    -Action Allow
Write-Host "Firewall rule added for TCP port 8765 (Private networks)." -ForegroundColor Green

New-NetFirewallRule `
    -DisplayName "R Control SSH (TCP 2222)" `
    -Direction Inbound `
    -Protocol TCP `
    -LocalPort 2222 `
    -Profile Private `
    -Action Allow
Write-Host "Firewall rule added for TCP port 2222 (Private networks, SSH)." -ForegroundColor Green
