# tools/ron_burgundy/updates.py
from __future__ import annotations

__version__ = "1.3.0"

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = "Railsification/ron-burgundy"   # Ron's own repo since ron-pi-v2.15.2
API = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
ASSET = "ron_burgundy_pi_monitor.zip"
CHECKSUM = ASSET + ".sha256"
VERSION_PATTERN = re.compile(r"^ron-pi-v(\d+)\.(\d+)\.(\d+)$")


def parse_tag(tag: str) -> tuple[int, int, int]:
    match = VERSION_PATTERN.fullmatch(tag)
    if not match:
        raise ValueError("Not a Ron Burgundy Pi release")
    return tuple(map(int, match.groups()))


def safe_zip_members(archive: zipfile.ZipFile) -> None:
    members=archive.infolist()
    if len(members)>400:
        raise ValueError("Release has too many files")
    for item in members:
        path = Path(item.filename)
        if path.is_absolute() or any(part in ("..", "") for part in path.parts):
            raise ValueError("Unsafe release path")
        # Reject links/other special files; only regular files and dirs.
        kind = (item.external_attr >> 16) & 0o170000
        if kind not in (0, 0o040000, 0o100000):
            raise ValueError("Unsafe release file type")
        if item.file_size > 9_000_000:
            raise ValueError("Release limits exceeded")


def asset_url(release: dict, name: str) -> str:
    matches = [x for x in release.get("assets", []) if x.get("name") == name]
    if len(matches) != 1 or not str(matches[0].get("browser_download_url", "")).startswith("https://"):
        raise ValueError("Missing approved release asset: " + name)
    return matches[0]["browser_download_url"]


def fetch_bytes(url: str, *, max_bytes: int) -> bytes:
    token = os.environ.get("RON_GITHUB_TOKEN", "").strip()
    headers = {"User-Agent": "Ron-Burgundy-Pi-Updater/1", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("Download size exceeded")
    return raw


def approved_release(local_version: str, *, release: dict, allow_prerelease: bool = False) -> bool:
    if release.get("draft") or (release.get("prerelease") and not allow_prerelease):
        return False
    return parse_tag(release.get("tag_name", "")) > parse_tag(local_version)


def run_upgrade(*, current_tag: str, auto_apply: bool, installer: str = "/opt/ron-burgundy/current/install.sh") -> str:
    """Read GitHub release metadata, verify signed-off asset SHA256, stage safely.

    Requires an already PUBLISHED approved release. Never executes remote text
    and never updates from branches/PRs. Optional token supports private repos.
    """
    releases = json.loads(fetch_bytes(API, max_bytes=700000).decode())
    if not isinstance(releases, list):
        raise ValueError("GitHub release list unavailable")
    compatible = [r for r in releases if isinstance(r, dict)
                  and VERSION_PATTERN.fullmatch(str(r.get("tag_name", "")))
                  and not r.get("draft") and not r.get("prerelease")]
    if not compatible:
        return "No approved Ron Pi release published yet"
    release = max(compatible, key=lambda r: parse_tag(r["tag_name"]))
    if not approved_release(current_tag, release=release):
        return "No newer approved release"
    tag = release["tag_name"]
    checksum_line = fetch_bytes(asset_url(release, CHECKSUM), max_bytes=256).decode().strip()
    parts = checksum_line.split()
    if len(parts) != 2 or parts[1].lstrip("*") != ASSET or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
        raise ValueError("Invalid release checksum")
    payload = fetch_bytes(asset_url(release, ASSET), max_bytes=15_000_000)
    if hashlib.sha256(payload).hexdigest() != parts[0]:
        raise ValueError("Release checksum mismatch")
    if not auto_apply:
        return f"Approved release {tag} is available but auto-apply is disabled"
    with tempfile.TemporaryDirectory(prefix="ron-update-") as temp:
        zip_path = Path(temp) / ASSET
        zip_path.write_bytes(payload)
        with zipfile.ZipFile(zip_path) as archive:
            safe_zip_members(archive)
            archive.extractall(Path(temp) / "stage")
        root = Path(temp) / "stage" / "tools" / "ron_burgundy"
        source = root / "install.sh"
        if not source.is_file():
            raise ValueError("Installer absent from approved release")
        # Run the STAGED installer, which keeps an atomic rollback snapshot.
        subprocess.run(["bash", str(source)], check=True, timeout=180, env={**os.environ, "RON_RELEASE_TAG": tag})
    return f"Installed {tag}"


def main() -> int:
    config_file = Path("/etc/ron-burgundy/update-policy.json")
    if not config_file.exists():
        print("Automatic updates not configured; no changes made")
        return 0
    conf = json.loads(config_file.read_text())
    current_tag = Path("/opt/ron-burgundy/current/.release-tag").read_text().strip()
    enabled = bool(conf.get("auto_apply", False))
    print(run_upgrade(current_tag=current_tag, auto_apply=enabled))
    return 0


if __name__ == "__main__":
    sys.exit(main())
