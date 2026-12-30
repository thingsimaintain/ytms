import os
import hashlib
import logging
import time

logger = logging.getLogger("ytms.navidrome")


def _password_auth(password):
    return {"p": f"enc:{hashlib.md5(password.encode()).hexdigest()}"}


def _get_config():
    url = os.environ.get("NAVIDROME_URL", "").rstrip("/")
    username = os.environ.get("NAVIDROME_USERNAME", "")
    password = os.environ.get("NAVIDROME_PASSWORD", "")
    music_path = os.environ.get("NAVIDROME_MUSIC_PATH", "")

    if not url:
        url = "http://localhost:4533"
    if url.endswith("/rest"):
        rest_base = url
    else:
        rest_base = f"{url}/rest"

    return rest_base, username, password, music_path


def is_configured():
    _, username, password, _ = _get_config()
    return bool(username and password)


def get_music_path():
    _, _, _, music_path = _get_config()
    return music_path


def _call(method, params=None, timeout=15):
    import requests

    rest_base, username, password, _ = _get_config()
    if not username or not password:
        raise ValueError("Navidrome not configured. Set NAVIDROME_URL, NAVIDROME_USERNAME, NAVIDROME_PASSWORD.")

    query = [
        ("u", username),
        ("v", "1.16.1"),
        ("c", "ytms"),
        ("f", "json"),
        ("p", f"enc:{hashlib.md5(password.encode()).hexdigest()}"),
    ]
    if params:
        query.extend(params)

    url = f"{rest_base}/{method}.view"
    resp = requests.get(url, params=query, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()

    if "subsonic-response" in data:
        sr = data["subsonic-response"]
        if sr.get("status") == "failed":
            raise RuntimeError(f"Subsonic API error: {sr.get('error', {}).get('message', 'unknown')}")
        return sr
    return data


def ping():
    _call("ping")
    return True


def start_scan():
    result = _call("startScan")
    logger.info("Navidrome scan started")
    return result


def get_scan_status():
    result = _call("getScanStatus")
    return result.get("scanStatus", {})


def wait_for_scan(poll_interval=3, timeout=300):
    elapsed = 0
    while elapsed < timeout:
        status = get_scan_status()
        if not status.get("scanning", False):
            count = status.get("count", "?")
            logger.info(f"Navidrome scan complete ({count} tracks)")
            return status
        time.sleep(poll_interval)
        elapsed += poll_interval
    logger.warning("Timed out waiting for Navidrome scan")
    return None


def search_track(title, artist=None):
    query = title
    if artist:
        query = f"{artist} - {title}"

    result = _call("search2", [("query", query)])

    match_result = result.get("searchResult2", {})
    songs = match_result.get("song", [])
    if not isinstance(songs, list):
        return []

    scored = []
    for item in songs:
        track_title = (item.get("title") or "").lower()
        item_artist = (item.get("artist") or "").lower()
        score = 0
        if title.lower() in track_title:
            score += 2
        if artist and artist.lower() in item_artist:
            score += 1
        scored.append((score, item))

    scored.sort(key=lambda x: -x[0])
    return [s[1] for s in scored]


def create_playlist(name, song_ids):
    if not song_ids:
        raise ValueError("No songs to add to playlist")

    params = [("name", name[:100])]
    for sid in song_ids:
        params.append(("songId", sid))

    result = _call("createPlaylist", params)
    logger.info(f"Created Navidrome playlist '{name}' with {len(song_ids)} tracks")
    return result


def make_playlist(name, tracks):
    if not is_configured():
        logger.warning("Navidrome not configured - skipping playlist creation. "
                       "Set NAVIDROME_URL, NAVIDROME_USERNAME, NAVIDROME_PASSWORD env vars.")
        return None

    logger.info("Triggering Navidrome scan to pick up new tracks...")
    start_scan()
    wait_for_scan()

    found_ids = []
    not_found = []
    for t in tracks:
        candidates = search_track(t["title"], t.get("artist"))
        if candidates:
            found_ids.append(candidates[0]["id"])
        else:
            not_found.append(t["title"])

    if not_found:
        logger.warning(f"Could not find {len(not_found)}/{len(tracks)} tracks in Navidrome: {', '.join(not_found[:5])}")

    if not found_ids:
        logger.warning("No tracks matched in Navidrome library")
        return None

    result = create_playlist(name, found_ids)
    logger.info(f"Created Navidrome playlist '{name}' with {len(found_ids)} songs")
    return result
