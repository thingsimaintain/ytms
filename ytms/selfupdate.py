import json
import os
import re
import subprocess
import sys
import time
import urllib.request

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
CACHE_TTL_SECONDS = 24 * 60 * 60
PIP_TIMEOUT_SECONDS = 180


def _default_log(msg):
    print(msg)


def _cache_file():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "ytms", "yt-dlp-version.json")


def _installed_ytdlp_version():
    try:
        from importlib.metadata import version
        return version("yt_dlp")
    except Exception:
        pass
    try:
        from yt_dlp.version import __version__
        return __version__
    except Exception:
        return None


def _version_key(version_str):
    key = []
    for part in str(version_str).strip().split("."):
        match = re.match(r"\d+", part)
        if not match:
            return None
        key.append(int(match.group(0)))
    return tuple(key)


def _cached_latest():
    try:
        with open(_cache_file(), "r") as fh:
            data = json.load(fh)
        if time.time() - float(data.get("checked_at", 0)) < CACHE_TTL_SECONDS:
            return data.get("latest") or None
    except Exception:
        pass
    return None


def _store_latest(latest):
    try:
        path = _cache_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            json.dump({"latest": latest, "checked_at": time.time()}, fh)
    except Exception:
        pass


def fetch_latest_version(timeout=5):
    request = urllib.request.Request(PYPI_URL, headers={"User-Agent": "ytms"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        return json.load(resp)["info"]["version"]


def get_update_available():
    installed = _installed_ytdlp_version()
    if not installed:
        return None
    latest = _cached_latest()
    if not latest:
        try:
            latest = fetch_latest_version()
        except Exception:
            return None
        _store_latest(latest)
    current_key = _version_key(installed)
    latest_key = _version_key(latest)
    if current_key is None or latest_key is None or latest_key <= current_key:
        return None
    return (installed, latest)


def update_ytdlp(log=None):
    log = log or _default_log
    available = get_update_available()
    if not available:
        return False
    installed, latest = available
    log(f"yt-dlp {installed} is outdated (latest: {latest}). Updating...")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "yt-dlp"],
            capture_output=True,
            text=True,
            timeout=PIP_TIMEOUT_SECONDS,
        )
    except Exception as e:
        log(f"Automatic yt-dlp update failed: {e}")
        return False
    if result.returncode != 0:
        lines = [l for l in (result.stderr or result.stdout or "").strip().splitlines() if l.strip()]
        log(f"Automatic yt-dlp update failed: {lines[-1] if lines else 'unknown error'}")
        return False
    log(f"Updated yt-dlp to {latest}.")
    return True
