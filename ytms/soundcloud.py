import re
import logging
from yt_dlp import YoutubeDL

logger = logging.getLogger("ytms.soundcloud")

SOUNDCLOUD_URL_RE = re.compile(r'^https?://(?:www\.|m\.)?soundcloud\.com/', re.IGNORECASE)

# SoundCloud has no standalone metadata helper; yt-dlp handles tracks, sets
# (albums) and search via its "scsearchN:" pseudo-URL scheme.


def is_soundcloud_url(url):
    return bool(url and SOUNDCLOUD_URL_RE.match(url.strip()))


def is_set_url(url):
    return bool(url and '/sets/' in url)


def _opts(flat=False):
    opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
        'ignoreerrors': True,
    }
    if flat:
        opts['extract_flat'] = True
    return opts


def _extract(url, flat=False):
    with YoutubeDL(_opts(flat=flat)) as ydl:
        return ydl.extract_info(url, download=False)


def _artist_of(info):
    return (
        info.get('artist')
        or info.get('album_artist')
        or info.get('uploader')
        or info.get('channel')
        or 'Unknown Artist'
    )


def _track_result(info, url=None):
    artist = _artist_of(info)
    webpage = info.get('webpage_url') or url or info.get('url')
    return {
        'resultType': 'song',
        'title': info.get('title') or 'Unknown',
        'artists': [{'name': artist}],
        'artist': artist,
        'url': webpage,
        'webpage_url': webpage,
        'duration': info.get('duration'),
        'thumbnails': info.get('thumbnails') or [],
        'source': 'soundcloud',
    }


def _set_result(info, url=None):
    artist = info.get('album_artist') or info.get('artist') or info.get('uploader') or 'Unknown Artist'
    title = info.get('title') or 'Unknown Album'
    webpage = info.get('webpage_url') or url or info.get('url')
    entries = info.get('entries') or []
    return {
        'resultType': 'album',
        'title': title,
        'artists': [{'name': artist}],
        'artist': artist,
        'album': {'name': title, 'artists': [{'name': artist}]},
        'url': webpage,
        'webpage_url': webpage,
        'year': info.get('release_year'),
        'trackCount': len(entries),
        'thumbnails': info.get('thumbnails') or [],
        'source': 'soundcloud',
    }


def search(query, limit=20):
    """Search SoundCloud tracks via yt-dlp and return result dicts."""
    query = (query or '').strip()
    if not query:
        return []
    info = _extract(f'scsearch{limit}:{query}', flat=True)
    if not info:
        return []
    results = []
    for entry in info.get('entries') or []:
        if not entry:
            continue
        results.append(_track_result(entry))
    return results


def resolve_url(url):
    """Resolve a SoundCloud track or set URL to a queueable result dict."""
    url = (url or '').strip()
    if not is_soundcloud_url(url):
        raise ValueError("Not a SoundCloud URL")

    info = _extract(url, flat=True)
    if not info:
        raise ValueError("Could not resolve SoundCloud URL")

    if info.get('_type') == 'playlist' or is_set_url(url):
        return _set_result(info, url)
    return _track_result(info, url)
