import re
import logging
import importlib.util
from yt_dlp import YoutubeDL

logger = logging.getLogger("ytms.bandcamp")

BANDCAMP_URL_RE = re.compile(
    r'^https?://(?:www\.|m\.)?([a-z0-9-]+)\.bandcamp\.com/',
    re.IGNORECASE,
)


def is_bandcamp_url(url):
    return bool(url and BANDCAMP_URL_RE.match(url.strip()))


def get_impersonate_target():
    """Return a yt-dlp impersonation target that bypasses Bandcamp's challenge."""
    if importlib.util.find_spec("curl_cffi") is None:
        return None
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget
        return ImpersonateTarget(client='safari')
    except Exception:
        return None


def _opts(flat=False):
    opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
        'ignoreerrors': True,
    }
    impersonate = get_impersonate_target()
    if impersonate is not None:
        opts['impersonate'] = impersonate
    if flat:
        opts['extract_flat'] = True
    return opts


def _extract(url, flat=False):
    with YoutubeDL(_opts(flat=flat)) as ydl:
        return ydl.extract_info(url, download=False)


def _artist_of(info, url=None):
    artist = (
        info.get('artist')
        or info.get('album_artist')
        or info.get('creator')
        or info.get('uploader')
        or info.get('channel')
    )
    if artist:
        return artist
    match = BANDCAMP_URL_RE.match((url or '').strip())
    if match:
        return match.group(1)
    return 'Unknown Artist'


def _track_result(info, url=None):
    artist = _artist_of(info, url)
    webpage = info.get('webpage_url') or url or info.get('url')
    return {
        'resultType': 'song',
        'title': info.get('track') or info.get('title') or 'Unknown',
        'artists': [{'name': artist}],
        'artist': artist,
        'album': {'name': info.get('album') or 'Singles', 'artists': [{'name': artist}]},
        'url': webpage,
        'webpage_url': webpage,
        'duration': info.get('duration'),
        'thumbnails': info.get('thumbnails') or [],
        'source': 'bandcamp',
    }


def _album_result(info, url=None):
    artist = _artist_of(info, url)
    title = info.get('title') or 'Unknown Album'
    webpage = info.get('webpage_url') or url or info.get('url')
    entries = [e for e in (info.get('entries') or []) if e]
    return {
        'resultType': 'album',
        'title': title,
        'artists': [{'name': artist}],
        'artist': artist,
        'album': {'name': title, 'artists': [{'name': artist}]},
        'url': webpage,
        'webpage_url': webpage,
        'year': info.get('release_year'),
        'trackCount': info.get('playlist_count') or len(entries),
        'thumbnails': info.get('thumbnails') or [],
        'source': 'bandcamp',
    }


def resolve_url(url):
    """Resolve a Bandcamp album or track URL to a queueable result dict."""
    url = (url or '').strip()
    if not is_bandcamp_url(url):
        raise ValueError("Not a Bandcamp URL")

    info = _extract(url, flat=True)
    if not info:
        raise ValueError("Could not resolve Bandcamp URL")

    is_album = info.get('_type') == 'playlist' or '/album/' in url
    if is_album:
        return _album_result(info, url)
    return _track_result(info, url)
