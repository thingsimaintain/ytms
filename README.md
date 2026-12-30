![ytms](logo.png)

A Python package for downloading music from YouTube Music with metadata.

## Installation

```bash
pip install .
```

## Usage

### CLI Usage

```bash
ytms
# compatibility alias
musicdl
```

### Python Usage

```python
from ytms import MusicDownloader
import logging

# Initialize
md = MusicDownloader()

# Search
results = md.search("Nothing Matters Vince Staples")
song_data = results[0]

# Download
# You can pass a standard Python logger and a callback function for status updates
md.download_item(
    song_data, 
    download_path="/path/to/downloads", 
    logger=logging.getLogger(__name__),
    status_callback=lambda msg: print(f"Status: {msg}")
)
```

## Features

- Search for songs and albums on YouTube Music.
- Download high-quality audio.
- Automatically tag files with metadata (Artist, Album, Track Number).
- Rich TUI interface with arrow-key multi-select search, per-track progress, parallel downloads, and copyable logs.
- It can also be referenced programatically
- SoundCloud support: search tracks, download single tracks, and download public
  sets/albums with metadata via the CLI or web UI (public, non-DRM tracks only;
  private/Go+ tracks are skipped).
- Bandcamp support: paste album or track links to download with metadata.

## SoundCloud

In the CLI, prefix a search query with `sc:` to search SoundCloud, or paste a
SoundCloud track/set URL into `Paste Link`. The web UI exposes a source selector
next to search and accepts SoundCloud URLs in the link panel.

```python
# Search SoundCloud
tracks = md.search_soundcloud("lofi hip hop", limit=10)

# Resolve and download a track or set/album
item = md.resolve_url("https://soundcloud.com/<artist>/<track>")
md.download_item(item, download_path="/path/to/downloads")
```

SoundCloud metadata (artist/uploader, album/set name, track number, genre, date)
is read by yt-dlp and finalized with the same tagging pass used for YouTube
Music downloads.

## Bandcamp

Paste a Bandcamp album or track URL into `Paste Link` in the CLI, or into the
link panel in the web UI. Downloading Bandcamp links uses `curl-cffi` for
browser impersonation so Bandcamp's anti-bot challenge can be resolved.

```python
item = md.resolve_url("https://janeremover.bandcamp.com/album/status-update-music")
md.download_item(item, download_path="/path/to/downloads")
```

## Parallel Downloads

Set `YTMS_PARALLEL` to control how many albums/items are downloaded at once
(default: 3). In the CLI you can also pass `--parallel N`.

## Web UI (Flask) 

A simple web interface is provided in `webapp.py` that mimics the CLI flow: search, queue items, and download in the background. To run:

```bash
pip install -r requirements.txt
python webapp.py
```
or 
```bash
docker build -t ytmdl-web .
docker run -p 5000:5000 ytmdl-web
```

Open http://127.0.0.1:5000 in your browser. The UI supports quick downloads, queueing multiple items, and shows basic status (polling).
