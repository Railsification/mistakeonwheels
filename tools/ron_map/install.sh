#!/usr/bin/env bash
# Installs Ron's map scanner as its own service next to Ron. Ron and Home Assistant are not changed.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
RAW=https://raw.githubusercontent.com/Railsification/mistakeonwheels/main/tools/ron_map
RON=ron-burgundy-local.service
systemctl cat "$RON" >/dev/null 2>&1 || RON=$(systemctl list-unit-files 'ron-burgundy*.service' --no-legend | awk '$1!~/update/{print $1; exit}')
[ -n "$RON" ] || { echo "Ron is not installed on this Pi"; exit 1; }

# Same user and adb settings as Ron, so the tablet already trusts it.
WHO=$(systemctl show -p User --value "$RON"); WHO=${WHO:-root}
GRP=$(id -gn "$WHO")
ADBENV=$(systemctl show -p Environment --value "$RON" | tr ' ' '\n' | grep -E '^(HOME|ANDROID_[A-Z_]+|ADB_[A-Z_]+)=' | sed 's/^/Environment=/' || true)

missing=()
python3 -c 'import numpy' 2>/dev/null || missing+=(python3-numpy)
python3 -c 'import PIL' 2>/dev/null || missing+=(python3-pil)
if [ ${#missing[@]} -gt 0 ]; then apt-get update -qq; apt-get install -y -qq --no-install-recommends "${missing[@]}"; fi

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
curl -fsSL "$RAW/ron_map_scan.py" -o "$TMP/ron_map_scan.py"
python3 "$TMP/ron_map_scan.py" --check || { echo "The scanner failed its self-check; nothing was installed"; exit 1; }
install -d -o "$WHO" -g "$GRP" -m 755 /opt/ron-map
install -o "$WHO" -g "$GRP" -m 644 "$TMP/ron_map_scan.py" /opt/ron-map/ron_map_scan.py

cat > /etc/systemd/system/ron-map-scan.service <<UNIT
[Unit]
Description=Ron whole-map scanner (!ron map)
After=network-online.target
Wants=network-online.target

[Service]
User=$WHO
Group=$GRP
$ADBENV
Environment=PYTHONDONTWRITEBYTECODE=1
StateDirectory=ron-map
WorkingDirectory=/opt/ron-map
ExecStart=/usr/bin/python3 /opt/ron-map/ron_map_scan.py
Restart=always
RestartSec=15
Nice=5
# Leave a shared adb server running when this restarts, so Ron is not disconnected.
KillMode=process
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/opt/ron-map /tmp
PrivateTmp=false

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q ron-map-scan.service
systemctl restart ron-map-scan.service
sleep 6
systemctl is-active -q ron-map-scan.service && echo "Map scanner is running. Use !ron map in Discord." || { journalctl -u ron-map-scan -n 20 --no-pager; exit 1; }
