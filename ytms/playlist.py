import os
import re
import logging
import json
import subprocess

logger = logging.getLogger("ytms.playlist")


def resolve_spotify_playlist(url):
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise ValueError(
            "Spotify credentials not configured. "
            "Set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET environment variables."
        )

    import requests

    m = re.search(r'(?:open\.spotify\.com/playlist/|spotify:playlist:)([A-Za-z0-9]+)', url)
    if not m:
        raise ValueError("Invalid Spotify playlist URL")
    playlist_id = m.group(1)

    token_resp = requests.post(
        "https://accounts.spotify.com/api/token",
        data={"grant_type": "client_credentials"},
        auth=(client_id, client_secret),
        timeout=15,
    )
    token_resp.raise_for_status()
    access_token = token_resp.json()["access_token"]

    headers = {"Authorization": f"Bearer {access_token}"}
    tracks = []
    next_url = f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks?limit=50"

    while next_url:
        resp = requests.get(next_url, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        for item in data["items"]:
            if item.get("track") and item["track"].get("name"):
                track = item["track"]
                artists = [a["name"] for a in track.get("artists", [])]
                tracks.append({
                    "title": track["name"],
                    "artist": artists[0] if artists else "Unknown Artist",
                    "artists": artists,
                    "album": (track.get("album") or {}).get("name", ""),
                })
        next_url = data.get("next")

    return tracks


def resolve_youtube_playlist(url):
    playlist_id = None
    m = re.search(r'[?&]list=([A-Za-z0-9_-]+)', url)
    if m:
        playlist_id = m.group(1)

    if not playlist_id:
        raise ValueError("Could not extract playlist ID from URL")

    try:
        result = subprocess.run(
            [
                "yt-dlp", "--flat-playlist", "--dump-json",
                "--no-warnings", f"https://www.youtube.com/playlist?list={playlist_id}",
            ],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f"yt-dlp failed: {result.stderr.strip()}")

        tracks = []
        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue
            info = json.loads(line)
            title = info.get("title", "Unknown")
            channel = (
                info.get("channel")
                or info.get("uploader")
                or info.get("playlist_uploader")
                or info.get("playlist_channel")
                or "Unknown Artist"
            )
            tracks.append({
                "title": title,
                "artist": channel,
                "artists": [channel],
                "album": info.get("playlist_title", ""),
                "url": f"https://www.youtube.com/watch?v={info['id']}" if info.get("id") else None,
            })
        return tracks
    except FileNotFoundError:
        raise RuntimeError("yt-dlp not found. Install it with: pip install yt-dlp")
    except subprocess.TimeoutExpired:
        raise RuntimeError("Timed out resolving YouTube playlist")


def resolve_playlist(url):
    url = url.strip()

    spotify_patterns = [
        r'open\.spotify\.com/playlist/',
        r'spotify:playlist:',
    ]
    for pat in spotify_patterns:
        if re.search(pat, url):
            logger.info("Detected Spotify playlist URL")
            return resolve_spotify_playlist(url)

    youtube_patterns = [
        r'youtube\.com/playlist',
        r'youtu\.be/.*[?&]list=',
        r'youtube\.com/watch.*[?&]list=',
    ]
    for pat in youtube_patterns:
        if re.search(pat, url):
            logger.info("Detected YouTube playlist URL")
            return resolve_youtube_playlist(url)

    raise ValueError(
        "Unrecognized playlist URL. Supported: Spotify (open.spotify.com/playlist/...) "
        "and YouTube (youtube.com/playlist?list=...)"
    )
