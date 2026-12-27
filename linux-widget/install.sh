#!/bin/sh
# R widget for Linux/Kali: copy + desktop entry. No sudo needed.
set -e
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config"
cp "$(dirname "$0")/r_widget.py" "$HOME/.local/bin/r-widget.py"
chmod +x "$HOME/.local/bin/r-widget.py"
cat > "$HOME/.local/share/applications/r-control-widget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=R Control Widget
Comment=R status ane R Drop Share
Exec=python3 $HOME/.local/bin/r-widget.py
Terminal=false
Categories=Utility;
EOF
if [ ! -f "$HOME/.config/rcontrol-widget.json" ]; then
  printf '{"host": "LAPTOP-IP:8765", "pin": "PAIRING-PIN"}\n' > "$HOME/.config/rcontrol-widget.json"
  chmod 600 "$HOME/.config/rcontrol-widget.json"
  echo "Config banavi: ~/.config/rcontrol-widget.json ma laptop IP + PIN nakho"
fi
echo "Thai gayu bhai: python3 ~/.local/bin/r-widget.py"
