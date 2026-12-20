#!/usr/bin/env bash
# tools/ron_burgundy/install.sh
set -euo pipefail
if [[ "$(id -u)" != 0 ]]; then echo 'Run install.sh with sudo' >&2; exit 1; fi
src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tag="${RON_RELEASE_TAG:-ron-pi-v2.8.2}"
if [[ ! "$tag" =~ ^ron-pi-v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then echo 'Invalid release tag' >&2; exit 1; fi
base=/opt/ron-burgundy
releases="$base/releases"
current="$base/current"
unit=/etc/systemd/system/ron-burgundy-local.service
legacy="$releases/legacy-pre-v2"
new="$releases/$tag"
export DEBIAN_FRONTEND=noninteractive
if ! command -v adb >/dev/null || ! command -v tesseract >/dev/null || ! dpkg -s python3-venv >/dev/null 2>&1; then
  apt-get update
  apt-get install -y adb tesseract-ocr python3-venv python3-pip
fi
install -d -m 755 "$base" "$releases"
install -d -m 700 /etc/ron-burgundy /var/lib/ron-burgundy
# Site-specific new event modules survive upgrades; only trusted admins may add files.
install -d -m 755 /etc/ron-burgundy/events
if [[ ! -f /etc/ron-burgundy/config.json ]]; then
  install -m 600 "$src/config.example.json" /etc/ron-burgundy/config.json
fi
if [[ ! -f /etc/ron-burgundy/bridge.env ]]; then
  install -m 600 "$src/bridge.env.example" /etc/ron-burgundy/bridge.env
fi
if [[ ! -f /etc/ron-burgundy/update-policy.json ]]; then
  install -m 600 "$src/update-policy.example.json" /etc/ron-burgundy/update-policy.json
fi
if [[ ! -x "$base/.venv/bin/python" ]]; then python3 -m venv "$base/.venv"; fi
if ! "$base/.venv/bin/python" -c 'import PIL' >/dev/null 2>&1; then
  "$base/.venv/bin/python" -m pip install --disable-pip-version-check 'Pillow>=10,<13'
fi
# One legacy rollback snapshot is retained when upgrading the old flat layout.
if [[ ! -L "$current" && -f "$base/dashboard.py" && ! -d "$legacy" ]]; then
  mkdir -p "$legacy"
  for file in dashboard.py pi_agent.py screen_state.py survey.py readings.py; do
    [[ ! -f "$base/$file" ]] || cp -a "$base/$file" "$legacy/$file"
  done
  printf '%s\n' ron-pi-v1.3.8 > "$legacy/.release-tag"
fi
previous=''
if [[ -L "$current" ]]; then previous="$(readlink -f "$current")"; fi
if [[ "$previous" == "$new" ]]; then
  echo "$tag is already installed and retained; no duplicate version created."
  exit 0
fi
unit_snapshot="$(mktemp -d)"
for fname in ron-burgundy-local.service ron-burgundy-update.service ron-burgundy-update.timer; do
  source_file="/etc/systemd/system/$fname"
  [[ ! -f "$source_file" ]] || cp -a "$source_file" "$unit_snapshot/$fname"
done
# Capture database using SQLite's online backup API before the switch.
if [[ -f /var/lib/ron-burgundy/ron.sqlite3 ]]; then
  RON_DB_SOURCE=/var/lib/ron-burgundy/ron.sqlite3 RON_DB_BACKUP=/var/lib/ron-burgundy/ron-before-update.sqlite3 "$base/.venv/bin/python" - <<'PYDB'
import os, sqlite3
with sqlite3.connect(os.environ['RON_DB_SOURCE']) as source:
    with sqlite3.connect(os.environ['RON_DB_BACKUP']) as dest:
        source.backup(dest)
PYDB
fi
staged="$(mktemp -d "$releases/.stage.XXXXXX")"
cleanup() { rm -rf -- "$staged" "$unit_snapshot"; }
trap cleanup EXIT
for filename in *.py install.sh *.service *.timer config.example.json update-policy.example.json bridge.env.example; do :; done
cp -a "$src/." "$staged/"
printf '%s\n' "$tag" > "$staged/.release-tag"
# Pre-flight before modifying live service or symlink.
"$base/.venv/bin/python" -m compileall -q "$staged"
for f in healer.py dashboard.py pi_agent.py screen_state.py survey.py readings.py navigation.py features.py calendar_scan.py calendar_events.py event_tabs.py vision_fallback.py updates.py event_rules.py event_planner.py event_intelligence.py ron_control.py wos_commands.py; do
  [[ -f "$staged/$f" ]] || { echo "Missing $f" >&2; exit 1; }
done
if [[ -e "$new" ]]; then echo "Refusing to overwrite an existing release: $new" >&2; exit 1; fi
mv "$staged" "$new"
mkdir -p "$base"
ln -sfn "$new" "$current.tmp"
mv -Tf "$current.tmp" "$current"
install -m 644 "$new/ron-burgundy-local.service" "$unit"
install -m 644 "$new/ron-burgundy-update.service" /etc/systemd/system/ron-burgundy-update.service
install -m 644 "$new/ron-burgundy-update.timer" /etc/systemd/system/ron-burgundy-update.timer
systemctl disable --now ron-burgundy.service >/dev/null 2>&1 || true
systemctl daemon-reload
systemctl enable ron-burgundy-local.service >/dev/null
systemctl restart ron-burgundy-local.service || echo 'Service restart returned an error; running rollback checks.' >&2
# Check both systemd AND the authenticated application status endpoint.
# A fresh Pi release can take longer than eight seconds to import its event
# modules and initialise SQLite.  A failed attempt must report the reason.
healthy=0
health_error='The application did not become ready'
for ((attempt=1; attempt<=45; attempt++)); do
  if ! systemctl is-active --quiet ron-burgundy-local.service; then
    health_error='The Ron service is not active'
  elif health_error=$(RON_RELEASE_TAG="$tag" "$base/.venv/bin/python" - <<'PYHEALTH' 2>&1
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen
try:
    key = Path('/etc/ron-burgundy/dashboard.key').read_text().strip()
    with urlopen('http://127.0.0.1:8765/api/status?token=' + quote(key), timeout=3) as response:
        data = json.load(response)
    actual = data.get('release_tag') if isinstance(data, dict) else None
    wanted = os.environ['RON_RELEASE_TAG']
    if actual != wanted:
        raise RuntimeError(f'Health endpoint reports {actual or "unknown"} instead of {wanted}')
except (OSError, ValueError, KeyError, URLError, HTTPError, RuntimeError) as exc:
    print('Health probe: ' + type(exc).__name__ + ': ' + str(exc)[:200])
    raise SystemExit(1) from None
PYHEALTH
  ); then
    healthy=1
    break
  fi
  sleep 1
done
if [[ "$healthy" != 1 ]]; then
  echo "New version did not pass health checks: $health_error" >&2
  echo 'Restoring previous release.' >&2
  if [[ -n "$previous" ]]; then
    ln -s "$previous" "$current.rollback"
    mv -Tf "$current.rollback" "$current"
  else
    rm -f "$current"
  fi
  for fname in ron-burgundy-local.service ron-burgundy-update.service ron-burgundy-update.timer; do
    dest="/etc/systemd/system/$fname"
    if [[ -f "$unit_snapshot/$fname" ]]; then
      cp -a "$unit_snapshot/$fname" "$dest"
    else
      rm -f -- "$dest"
    fi
  done
  systemctl daemon-reload
  if systemctl restart ron-burgundy-local.service && systemctl is-active --quiet ron-burgundy-local.service; then
    # This tag was never activated successfully.  Its only files live here;
    # /etc and /var/lib retain all saved settings and state.
    [[ "$(readlink -f "$current")" != "$new" ]] && rm -rf -- "$new"
    echo 'Previous Ron service restored; failed release directory removed.' >&2
  else
    echo 'Previous service could not be verified; failed files retained for diagnosis.' >&2
  fi
  exit 1
fi
# Explicit one-time opt-in: the user's install command may enable monitoring.
# Keep all existing calibration, routes and data intact, and preserve the
# saved On/Off choice across every later reboot or update.
if [[ "${RON_ENABLE_MONITOR:-0}" == "1" ]]; then
  config=/etc/ron-burgundy/config.json
  if [[ -f "$config" ]]; then
    cp -an "$config" /var/lib/ron-burgundy/config-before-monitor-enable-v251.json
    "$base/.venv/bin/python" - <<'PYMON'
import json, os, pathlib, tempfile
path = pathlib.Path('/etc/ron-burgundy/config.json')
conf = json.loads(path.read_text(encoding='utf-8'))
if not isinstance(conf, dict):
    raise SystemExit('Monitor configuration must be a JSON object')
conf['monitor_enabled'] = True
fd, name = tempfile.mkstemp(prefix='.ron-config-', dir=str(path.parent))
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(conf, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(name, path)
finally:
    if os.path.exists(name):
        os.unlink(name)
PYMON
    systemctl restart ron-burgundy-local.service
    systemctl is-active --quiet ron-burgundy-local.service || {
      echo 'Ron monitor service failed to restart after activation' >&2
      exit 1
    }
    echo 'Automatic monitoring enabled; it will resume on future restarts.'
  fi
fi
# Explicit owner-requested opt-in, without silently changing unrelated settings.
# Existing installations may have saved auto_apply=false in earlier packages.
if [[ "${RON_ENABLE_UPDATES:-0}" == "1" ]]; then
  "$base/.venv/bin/python" - <<'PYUP'
import json, os, pathlib, tempfile
path = pathlib.Path('/etc/ron-burgundy/update-policy.json')
conf = json.loads(path.read_text(encoding='utf-8'))
if not isinstance(conf, dict):
    raise SystemExit('Update policy must be a JSON object')
conf['auto_apply'] = True
fd, name = tempfile.mkstemp(prefix='.ron-update-policy-', dir=str(path.parent))
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(conf, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(name, path)
finally:
    if os.path.exists(name):
        os.unlink(name)
PYUP
fi
# Apply the existing operator-approved GitHub Release update policy.
# No release is installed without the pinned asset SHA256 verification in updates.py.
if "$base/.venv/bin/python" - <<'PYAUTO'
import json
from pathlib import Path
policy = Path('/etc/ron-burgundy/update-policy.json')
try:
    enabled = json.loads(policy.read_text()).get('auto_apply') is True
except (OSError, ValueError):
    enabled = False
raise SystemExit(0 if enabled else 1)
PYAUTO
then
  systemctl enable --now ron-burgundy-update.timer >/dev/null
  echo 'Automatic checks for approved GitHub Releases enabled.'
else
  systemctl disable --now ron-burgundy-update.timer >/dev/null 2>&1 || true
  echo 'Automatic GitHub release updates disabled by saved policy.'
fi
# Legacy flat code remains as first-boot rollback; all later releases use the
# release symlink. Keep current + one previous release, excluding the legacy
# rollback snapshot; never remove data in /var/lib or /etc.
for folder in "$releases"/ron-pi-v*; do
  [[ -d "$folder" ]] || continue
  if [[ "$folder" != "$new" && "$folder" != "$previous" ]]; then rm -rf -- "$folder"; fi
done
for dir in /tmp/ron-local-install /tmp/ron-local-v*; do
  [[ ! -d "$dir" || -L "$dir" || "$src" == "$dir"* ]] || rm -rf -- "$dir"
done
rm -f -- /tmp/ron_burgundy_pi_integrated_v*.zip /tmp/ron_burgundy_pi_monitor_v*.zip /tmp/ron_burgundy_pi_framework_v*.zip /tmp/ron_burgundy_bridge_v*.zip /tmp/ron_burgundy_pi_calibration_v*.zip /tmp/ron_burgundy_pi_auto_events_v*.zip /tmp/ron_burgundy_pi_event_schedule_v*.zip /tmp/ron_burgundy_pi_hotbot_v*.zip
# With a healthy current release and one versioned rollback, the old flat
# pre-v2 code and duplicated legacy snapshot serve no purpose. Data in /etc
# and /var/lib are deliberately untouched.
if [[ -n "$previous" && -d "$previous" ]]; then
  for file in dashboard.py pi_agent.py screen_state.py survey.py readings.py; do
    rm -f -- "$base/$file"
  done
  rm -rf -- "$legacy"
fi
# Clear obsolete installation archives from the logged-in operator home.
# Keep this version as the only download ZIP; installed rollback code is kept
# separately in /opt/ron-burgundy/releases. Never delete unrelated files.
for home in /home/railsification; do
  [[ -d "$home" && ! -L "$home" ]] || continue
  for archive in "$home"/ron_burgundy_pi_hotbot_v*.zip; do
    [[ -f "$archive" && ! -L "$archive" ]] || continue
    [[ "$archive" == "$home/ron_burgundy_pi_hotbot_v${tag#ron-pi-v}.zip" ]] || rm -f -- "$archive"
  done
  for archive in "$home"/HotBot_Ron_Pi_Bridge_v*.zip "$home"/ron_burgundy_bridge_v*.zip "$home"/ron_burgundy_pi_monitor_v*.zip; do
    [[ -f "$archive" && ! -L "$archive" ]] || continue
    rm -f -- "$archive"
  done
done
# Only remove our bootstrap extraction directory, never an arbitrary src tree.
case "$src" in
  /tmp/ron-local-v*/tools/ron_burgundy) rm -rf -- "${src%/tools/ron_burgundy}" ;;
esac
# Remove install leftovers from the operator's home after a healthy install:
# the downloaded ZIP(s) and unpacked ron-vX.Y.Z folders. Strict name patterns,
# no symlinks, nothing outside these homes; config, data, the current release
# and its rollback live elsewhere and are never touched here.
homes=(/home/railsification)
if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != root && "$SUDO_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then homes+=("/home/$SUDO_USER"); fi
for home in "${homes[@]}"; do
  [[ -d "$home" && ! -L "$home" ]] || continue
  for archive in "$home"/ron_burgundy_pi_v[0-9]*.zip; do
    [[ -f "$archive" && ! -L "$archive" ]] && rm -f -- "$archive"
  done
  for folder in "$home"/ron-v[0-9]*.[0-9]*.[0-9]*; do
    [[ -d "$folder" && ! -L "$folder" && -f "$folder/tools/ron_burgundy/install.sh" ]] && rm -rf -- "$folder"
  done
done
ip="$(hostname -I | awk '{print $1}')"
key="$(cat /etc/ron-burgundy/dashboard.key)"
echo "Installed and health-checked: $tag"
echo "Dashboard: http://${ip}:8765/?token=${key}"
echo 'Existing settings/readings preserved. Current release plus one rollback retained. Install files cleaned up.'
