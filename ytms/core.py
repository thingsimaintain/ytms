import os
import re
import logging
import threading
import unicodedata
from collections import Counter
from PIL import Image
from ytmusicapi import YTMusic
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3NoHeaderError # type: ignore
from yt_dlp import YoutubeDL
from yt_dlp.postprocessor import PostProcessor, EmbedThumbnailPP

from .soundcloud import (
    is_soundcloud_url,
    resolve_url as resolve_soundcloud_url,
    search as search_soundcloud_tracks,
)
from .bandcamp import (
    is_bandcamp_url,
    resolve_url as resolve_bandcamp_url,
    get_impersonate_target as get_bandcamp_impersonate,
)

# Default logger if none provided
default_logger = logging.getLogger("ytms")
default_logger.addHandler(logging.NullHandler())


class CropThumbnailPP(PostProcessor):
    """Crops wide (rectangular) thumbnails to a center square before they are embedded as cover art."""

    def run(self, info):
        """
        Crop any downloaded thumbnail files to a centre square based on height.

        Called by yt-dlp during the post_process stage. Each entry in
        ``info['thumbnails']`` that has a ``filepath`` key points to an image
        file on disk. If that image is wider than it is tall the excess width
        is trimmed symmetrically so the result is height×height pixels.

        Args:
            info (dict): yt-dlp info dict for the current media item.

        Returns:
            tuple: ([], info) – no files are deleted, info is passed through.
        """
        for thumb in (info.get('thumbnails') or []):
            path = thumb.get('filepath')
            if not path or not os.path.exists(path):
                continue
            try:
                with Image.open(path) as img:
                    width, height = img.size
                    if width > height:
                        left = (width - height) // 2
                        img.crop((left, 0, left + height, height)).save(path)
            except Exception as e:
                self.report_warning(f'Could not crop thumbnail {path}: {e}')
        return [], info

class MusicDownloader:
    def __init__(self):
        self.ytmusic = YTMusic()
        self._ytmusic_lock = threading.Lock()

    def search(self, query, filter=None, limit=50):
        if filter:
            with self._ytmusic_lock:
                return self.ytmusic.search(query, filter=filter, limit=limit)

        # Unfiltered ytmusicapi search often only returns a handful of top
        # songs (and sometimes an artist) and omits albums. Fetch both songs
        # and albums explicitly and interleave them so both are discoverable.
        try:
            with self._ytmusic_lock:
                albums = self.ytmusic.search(query, filter='albums', limit=limit) or []
        except Exception:
            albums = []
        try:
            with self._ytmusic_lock:
                songs = self.ytmusic.search(query, filter='songs', limit=limit) or []
        except Exception:
            songs = []

        results = []
        seen = set()
        for i in range(max(len(albums), len(songs))):
            for res in (
                albums[i] if i < len(albums) else None,
                songs[i] if i < len(songs) else None,
            ):
                if not res:
                    continue
                key = (
                    res.get('resultType'),
                    res.get('videoId'),
                    res.get('browseId'),
                    res.get('playlistId'),
                    res.get('title'),
                )
                if key in seen:
                    continue
                seen.add(key)
                results.append(res)
                if len(results) >= limit:
                    return results
        return results

    def search_soundcloud(self, query, limit=20):
        return search_soundcloud_tracks(query, limit=limit)

    @staticmethod
    def _safe_name(name):
        name = re.sub(r'[/\\:*?"<>|]+', '_', str(name)).strip('. ')
        return name or 'Unknown'

    def resolve_url(self, url):
        url = url.strip()
        if is_soundcloud_url(url):
            return resolve_soundcloud_url(url)
        if is_bandcamp_url(url):
            return resolve_bandcamp_url(url)

        # Browse URL: music.youtube.com/browse/MPREb_xxx
        browse_match = re.search(r'browse/([A-Za-z0-9_-]+)', url)
        if browse_match:
            browse_id = browse_match.group(1)
            if browse_id.startswith('MPREb_'):
                try:
                    with self._ytmusic_lock:
                        album = self.ytmusic.get_album(browse_id)
                    return {
                        'resultType': 'album',
                        'title': album['title'],
                        'artists': album.get('artists', [{'name': 'Unknown Artist'}]),
                        'browseId': browse_id,
                        'year': album.get('year'),
                        'thumbnails': album.get('thumbnails', []),
                    }
                except Exception:
                    pass

        # Playlist URL: music.youtube.com/playlist?list=OLAK5uy_xxx
        playlist_match = re.search(r'[?&]list=([A-Za-z0-9_-]+)', url)
        if playlist_match:
            list_id = playlist_match.group(1)
            if list_id.startswith('OLAK5uy_'):
                try:
                    with self._ytmusic_lock:
                        playlist = self.ytmusic.get_playlist(list_id)
                    return {
                        'resultType': 'album',
                        'title': playlist['title'],
                        'artists': [{'name': playlist.get('owner', {}).get('name', 'Unknown Artist')}],
                        'browseId': list_id,
                        'year': None,
                        'thumbnails': playlist.get('thumbnails', []),
                    }
                except Exception:
                    pass

        return None

    @staticmethod
    def _normalize(s):
        s = unicodedata.normalize('NFKC', s)
        return ' '.join(s.split())

    def finalize_metadata(self, folder_path, main_artist, logger=None):
        """
        Ensures all tracks in a folder share consistent album grouping tags
        (album, albumartist, date, discnumber) so Navidrome never splits them.
        """
        if not logger: logger = default_logger
        if not os.path.exists(folder_path): return

        album_name = os.path.basename(folder_path)
        logger.info(f"Finalizing Metadata for: {album_name}")
        
        files = sorted([f for f in os.listdir(folder_path) if f.endswith(".mp3")])
        if not files:
            return

        reads = []
        for filename in files:
            file_path = os.path.join(folder_path, filename)
            try:
                audio = EasyID3(file_path)
            except ID3NoHeaderError:
                audio = EasyID3()
                audio.save(file_path)

            prefix = filename.split(" - ")[0]
            track_num = str(int(prefix)) if prefix.isdigit() else ''

            reads.append({
                'file': filename,
                'path': file_path,
                'audio': audio,
                'tracknumber': track_num,
                'date': str(audio.get('date', [''])[0]).strip(),
                'disc': str(audio.get('discnumber', [''])[0]).strip(),
            })

        # Derive consensus date (most common across files)
        dates = [r['date'] for r in reads if r['date']]
        consensus_date = ''
        if dates:
            consensus_date = Counter(dates).most_common(1)[0][0]

        # Write consistent tags
        for r in reads:
            r['audio']['albumartist'] = main_artist
            r['audio']['album'] = self._normalize(album_name)

            if r['tracknumber']:
                r['audio']['tracknumber'] = r['tracknumber']

            if consensus_date and r['date'] != consensus_date:
                r['audio']['date'] = consensus_date

            if not r['disc']:
                r['audio']['discnumber'] = '1'

            r['audio'].save()
            logger.debug(f"Tagged: {r['file']}")

    def crop_images_in_folder(self, folder_path, logger=None):
        """
        Recursively scans folder for images that are wider than tall (pillarboxed) and crops them to a center square.
        """
        if not logger: logger = default_logger
        if not os.path.exists(folder_path): 
            logger.error(f"Path not found: {folder_path}")
            return

        logger.info(f"Recursively scanning for images to crop in: {folder_path}")
        
        count = 0
        scanned_files = 0
        scanned_folders = 0
        
        # Folders to ignore
        ignored_dirs = {'.git', '__pycache__', 'node_modules', 'venv', 'env', '.vscode', 'ytms.egg-info', 'build', 'dist'}

        for root, dirs, files in os.walk(folder_path):
            # Modify dirs in-place to skip ignored directories
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            
            scanned_folders += 1
            for file in files:
                if file.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
                    scanned_files += 1
                    image_path = os.path.join(root, file)
                    try:
                        with Image.open(image_path) as img:
                            width, height = img.size
                            # If width is significantly larger than height (e.g. > 5% difference), crop to square
                            if width > height * 1.05: 
                                new_width = height
                                left = int((width - new_width) / 2)
                                top = 0
                                right = int((width + new_width) / 2)
                                bottom = height
                                
                                img_cropped = img.crop((left, top, right, bottom))
                                img_cropped.save(image_path)
                                logger.info(f"Cropped: {file} ({width}x{height} -> {new_width}x{height})")
                                count += 1
                    except Exception as e:
                        logger.error(f"Error cropping {file}: {e}")
        
        logger.info(f"Finished. Scanned {scanned_folders} folders, {scanned_files} images. Cropped {count} images.")

    def download_item(self, data, download_path=None, logger=None, status_callback=None, progress_callback=None):
        """
        Downloads a song or album.
        
        Args:
            data (dict): The metadata object from search results.
            download_path (str, optional): Target directory. Defaults to CWD.
            logger (object, optional): Logger object with debug/info/warning/error methods.
            status_callback (callable, optional): Function to receive status strings (e.g. "Downloading...").
            progress_callback (callable, optional): Function receiving per-track dicts with title/index/total.
        """
        if not logger: logger = default_logger
        
        try:
            item_type = data['resultType']
            title = data.get('title', data.get('artist', 'Unknown'))
            
            # Determine Album Artist (used for folder structure + albumartist tag)
            # For songs, prefer the album's artist list so all tracks from
            # the same album get a consistent albumartist regardless of the
            # track-level featured-artist order.
            main_artist = "Unknown Artist"
            if item_type in ("song", "video"):
                album_data = data.get('album')
                if album_data and isinstance(album_data, dict):
                    album_artists = album_data.get('artists')
                    if album_artists:
                        main_artist = album_artists[0]['name']
            if main_artist == "Unknown Artist":
                if 'artists' in data and data['artists']:
                    main_artist = data['artists'][0]['name']
                elif 'artist' in data:
                    main_artist = data['artist']

            # Setup Paths
            if download_path:
                base_dir = download_path
            else:
                base_dir = os.getcwd()
            
            cookie_path = os.path.join(os.getcwd(), "cookies.txt")
            has_cookies = os.path.exists(cookie_path)

            video_id = data.get('videoId')
            browse_id = data.get('browseId')
            source = data.get('source')
            direct_url = data.get('url') or data.get('webpage_url')
            
            ydl_opts = {
                'format': 'bestaudio/best',
                'cookiefile': 'cookies.txt' if has_cookies else None,
                'ignoreerrors': True,  # Skip unavailable tracks instead of aborting
                'noplaylist': False,
                'postprocessors': [
                    {'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'},
                    {'key': 'FFmpegMetadata'},
                ],
                'writethumbnail': True,
                'quiet': True,  # Important: We suppress stdout, use logger instead
                'logger': logger, # Route logs to Right Panel
            }
            if source == 'bandcamp':
                impersonate = get_bandcamp_impersonate()
                if impersonate is not None:
                    ydl_opts['impersonate'] = impersonate

            last_track_key = None

            def _progress_hook(d):
                nonlocal last_track_key
                if not progress_callback or d.get('status') not in ('downloading', 'finished'):
                    return
                info = d.get('info_dict') or {}
                track_title = info.get('track') or info.get('title')
                if not track_title:
                    return
                index = info.get('playlist_index')
                if index is None:
                    index = info.get('track_number')
                total = (
                    info.get('playlist_count')
                    or info.get('n_entries')
                    or info.get('playlist_total')
                    or data.get('trackCount')
                )
                key = (track_title, index, total)
                if key == last_track_key:
                    return
                last_track_key = key
                try:
                    progress_callback({
                        'title': track_title,
                        'index': index,
                        'total': total,
                    })
                except Exception:
                    pass

            ydl_opts['progress_hooks'] = [_progress_hook]

            target_folder = ""
            url = ""

            if item_type == "album":
                playlist_id = data.get('playlistId')
                if source in ('soundcloud', 'bandcamp') and direct_url:
                    url = direct_url
                elif playlist_id and playlist_id.startswith('OLAK5uy_'):
                    # Search results already include the audio playlist ID;
                    # using it directly avoids an extra get_album call (and
                    # works for albums whose browse page is unavailable).
                    url = f"https://music.youtube.com/playlist?list={playlist_id}"
                elif browse_id and browse_id.startswith('OLAK5uy_'):
                    # Already resolved to audio playlist ID
                    url = f"https://music.youtube.com/playlist?list={browse_id}"
                else:
                    # Resolve the album browseId to its audioPlaylistId so yt-dlp
                    # can download it via the standard playlist URL.  The browse
                    # URL (MPREb_*) no longer works with recent yt-dlp versions.
                    try:
                        with self._ytmusic_lock:
                            album_info = self.ytmusic.get_album(browse_id)
                        playlist_id = album_info.get('audioPlaylistId')
                    except Exception as e:
                        logger.error(f"Failed to resolve album to playlist: {e}")
                        raise
                    if not playlist_id:
                        raise ValueError(f"Could not find audioPlaylistId for album {browse_id}")
                    url = f"https://music.youtube.com/playlist?list={playlist_id}"
                artist_dir = self._safe_name(main_artist)
                album_dir = self._safe_name(title)
                ydl_opts['outtmpl'] = f'{base_dir}/{artist_dir}/{album_dir}/%(playlist_index)02d - %(title)s.%(ext)s'
                target_folder = f'{base_dir}/{artist_dir}/{album_dir}'

            elif item_type == "song" or item_type == "video":
                if source in ('soundcloud', 'bandcamp') and direct_url:
                    url = direct_url
                else:
                    url = f"https://music.youtube.com/watch?v={video_id}"
                
                album_data = data.get('album')
                if album_data and isinstance(album_data, dict):
                    album_name = album_data.get('name', 'Singles')
                else:
                    album_name = 'Singles'
                
                artist_dir = self._safe_name(main_artist)
                album_dir = self._safe_name(album_name)
                ydl_opts['outtmpl'] = f'{base_dir}/{artist_dir}/{album_dir}/%(title)s.%(ext)s'
                target_folder = f'{base_dir}/{artist_dir}/{album_dir}'
            
            elif item_type == "artist":
                logger.error("Artist batch download not supported. Skipping.")
                return

            # Start Download
            if status_callback: status_callback("Downloading...")
            
            with YoutubeDL(ydl_opts) as ydl: # type: ignore
                # CropThumbnailPP must run before EmbedThumbnail so the
                # thumbnail is square by the time it is embedded as cover art.
                ydl.add_post_processor(CropThumbnailPP(), when='post_process')
                ydl.add_post_processor(EmbedThumbnailPP(ydl), when='post_process')
                ydl.download([url])            
            # Tagging
            if status_callback: status_callback("Finalizing Tags...")
            self.finalize_metadata(target_folder, main_artist, logger)
            
            logger.info(f"Completed: {title}")

        except Exception as e:
            logger.error(f"Error: {e}")
            raise e

    def search_best_match(self, title, artist=None, logger=None):
        if not logger:
            logger = default_logger
        try:
            query = f"{artist} - {title}" if artist else title
            results = self.ytmusic.search(query, filter="songs", limit=5)
            for r in results:
                if r.get("resultType") != "song":
                    continue
                r_title = (r.get("title") or "").lower()
                if title.lower() in r_title:
                    return r
            if results:
                return results[0]
        except Exception as e:
            logger.warning(f"Search failed for '{title}': {e}")
        return None

    def download_from_external_playlist(self, tracks, playlist_name, download_path=None, logger=None, status_callback=None, navidrome_callback=None):
        if not logger:
            logger = default_logger
        logger.info(f"Processing external playlist: '{playlist_name}' ({len(tracks)} tracks)")

        downloaded = []
        failed = []

        for i, track in enumerate(tracks):
            title = track["title"]
            artist = track.get("artist", "")
            logger.info(f"[{i+1}/{len(tracks)}] Searching: {artist} - {title}")
            if status_callback:
                status_callback(f"Searching ({i+1}/{len(tracks)}): {title}")

            result = self.search_best_match(title, artist, logger)
            if result:
                logger.info(f"  Found: {result.get('title')} (videoId={result.get('videoId')})")
                if status_callback:
                    status_callback(f"Downloading ({i+1}/{len(tracks)}): {title}")
                try:
                    self.download_item(result, download_path=download_path, logger=logger, status_callback=status_callback)
                    downloaded.append({"title": title, "artist": artist, "file": result.get("title")})
                except Exception as e:
                    logger.error(f"  Failed to download '{title}': {e}")
                    failed.append({"title": title, "artist": artist, "reason": str(e)})
            else:
                logger.warning(f"  No match found for '{title}' by '{artist}'")
                failed.append({"title": title, "artist": artist, "reason": "No match found"})

        logger.info(f"Playlist '{playlist_name}' complete: {len(downloaded)} downloaded, {len(failed)} failed")

        if navidrome_callback and downloaded:
            try:
                navidrome_callback(playlist_name, downloaded)
            except Exception as e:
                logger.warning(f"Navidrome playlist creation failed: {e}")

        return {"downloaded": downloaded, "failed": failed}
