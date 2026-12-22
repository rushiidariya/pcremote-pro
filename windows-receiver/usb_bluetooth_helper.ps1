# R Control v3.2 — USB & Bluetooth Connection Helper (Windows)
# Run this if you want to connect your iPhone to R Control without Wi-Fi.
Write-Host "=== R Control USB / Bluetooth Network Addresses ===" -ForegroundColor Cyan
Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object InterfaceAlias, IPAddress |
    Format-Table -AutoSize

Write-Host "Tip for USB:" -ForegroundColor Yellow
Write-Host "  1. Plug your iPhone into Windows with a Lightning/USB-C cable."
Write-Host "  2. Turn on Personal Hotspot on your iPhone (USB Only works even with mobile data off)."
Write-Host "  3. Use the 'Apple Mobile Device Ethernet' IP shown above (usually http://172.20.10.x:8765)."
Write-Host ""
Write-Host "Tip for Bluetooth:" -ForegroundColor Yellow
Write-Host "  1. Pair your iPhone & Windows PC in Bluetooth Settings."
Write-Host "  2. In Windows Control Panel -> Devices and Printers -> right-click iPhone -> Connect using -> Access point."
Write-Host "  3. Use the Bluetooth Network Connection IP shown above."
pause
